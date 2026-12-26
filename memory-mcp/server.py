"""memory-mcp — thin MCPServer wrapper around fieldworks.memory.

Startup:
  python server.py

Environment:
  MEMORY_MCP_PORT       (default 8006)
  LADYBUG_DB_PATH       path to LadybugDB database directory
  DUCKDB_PATH           path to DuckDB file
  SPECIALIST_MEMORY_DIR directory for per-specialist markdown files
  DUCKDB_SYNC_INTERVAL  seconds between InfluxDB → DuckDB syncs (default 3600)
  INFLUXDB_URL / INFLUXDB_TOKEN / INFLUXDB_ORG / INFLUXDB_BUCKET
  TOPOLOGY_FILE         path to topology.yaml (default: repo root) — used to
                        auto-seed LadybugDB's static layer on first boot
  KNOWLEDGE_DUCKDB_PATH path to the knowledge/RAG DuckDB file (separate from
                        DUCKDB_PATH — own file, sidesteps verifying DuckDB's
                        multi-connection-per-file behavior under concurrent
                        writes from two clients)
  KNOWLEDGE_DOCS_DIR    directory of facility docs (.md/.txt/.pdf) to ingest
                        on every boot; unchanged files are skipped via
                        content-hash comparison
"""

import asyncio
import dataclasses
import functools
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from dotenv import load_dotenv
from fieldworks.service_env import check_env_file

check_env_file(
    Path(__file__).parent.parent / ".env"
)  # before load_dotenv: see fieldworks.service_env
load_dotenv(dotenv_path=Path(__file__).parent.parent / ".env")

from fieldworks.service_logging import setup_logging  # noqa: E402

setup_logging(__file__, "memory_mcp")
logger = logging.getLogger(__name__)

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

import topology as _topo_loader
from fieldworks.memory import (
    AnalyticalClient,
    AnalyticalConfig,
    FastEmbedProvider,
    GraphClient,
    GraphConfig,
    KnowledgeClient,
    KnowledgeConfig,
    SpecialistMemory,
    aggregate_specialist_query,
)
from fieldworks.topology import seed_topology

PORT = int(os.environ.get("MEMORY_MCP_PORT", 8006))

graph = GraphClient(
    GraphConfig(
        db_path=os.environ.get("LADYBUG_DB_PATH", "../data/ladybugdb/fieldworks.db")
    )
)
analytical = AnalyticalClient(
    AnalyticalConfig(
        db_path=os.environ.get("DUCKDB_PATH", "../data/duckdb/analytical.duckdb"),
        process_table="wtp_process",
        fault_events_table="wtp_fault_events",
        influxdb_url=os.environ.get("INFLUXDB_URL", "http://localhost:8086"),
        influxdb_token=os.environ.get("INFLUXDB_TOKEN", ""),
        influxdb_org=os.environ.get("INFLUXDB_ORG", "waterworks"),
        influxdb_bucket=os.environ.get("INFLUXDB_BUCKET", "waterworks"),
        influxdb_measurement="wtp_process",
        sync_window_days=90,
        sync_interval_seconds=int(os.environ.get("DUCKDB_SYNC_INTERVAL", "3600")),
    )
)
specialist_mem = SpecialistMemory(
    os.environ.get("SPECIALIST_MEMORY_DIR", "../data/specialist-memory")
)
knowledge = KnowledgeClient(
    KnowledgeConfig(
        db_path=os.environ.get(
            "KNOWLEDGE_DUCKDB_PATH", "../data/duckdb/knowledge.duckdb"
        ),
        chunks_table="wtp_knowledge_chunks",
        files_table="wtp_knowledge_files",
    ),
    embedding_provider=FastEmbedProvider(),
)
KNOWLEDGE_DOCS_DIR = os.environ.get("KNOWLEDGE_DOCS_DIR", "../data/knowledge-docs")


def _dump(obj) -> str:
    """json.dumps with fallback for datetime and other non-serializable types."""
    return json.dumps(
        obj, default=lambda x: x.isoformat() if hasattr(x, "isoformat") else str(x)
    )


def _explain_unknown(tool):
    """Tell the caller which unit, fault mode or incident isn't in the graph.
    MCPServer hides the message of any exception but ToolError."""

    @functools.wraps(tool)
    def wrapped(*args, **kwargs):
        try:
            return tool(*args, **kwargs)
        except LookupError as exc:
            raise ToolError(str(exc)) from exc

    return wrapped


def _maybe_seed_from_topology() -> None:
    """Bootstrap the static layer from topology.yaml on first boot (empty DB).
    Also warms the LadybugDB connection — query_graph() triggers lazy connect
    and schema creation.
    """
    rows = graph.query_graph("MATCH (f:Facility) RETURN count(f) AS c")
    if rows and rows[0]["c"] > 0:
        return
    topology = _topo_loader.load()
    counts = seed_topology(topology, graph)
    logger.info("seeded from topology.yaml: %s", counts)


def _maybe_ingest_knowledge_docs() -> None:
    """Runs every boot (unlike _maybe_seed_from_topology's one-shot gate) —
    content-hash comparison inside ingest_directory makes it a no-op for
    unchanged files, so this is how docs added/edited between restarts get
    picked up.
    """
    if not Path(KNOWLEDGE_DOCS_DIR).exists():
        return
    result = knowledge.ingest_directory(KNOWLEDGE_DOCS_DIR)
    logger.info("knowledge ingest: %s", result)


_startup_done = False


@asynccontextmanager
async def _lifespan(server: MCPServer) -> AsyncIterator[None]:
    # mcp SDK's Server.run() enters this context manager once per SSE session,
    # not once per process — see mcp/server/lowlevel/server.py's run(): `async
    # with self.lifespan(self) as lifespan_context` lives inside the method
    # handle_sse() calls on every new connection. This codebase opens a fresh
    # SSE session per tool call (see mcp_client.py), so without this guard,
    # every single tool call re-ran the knowledge ingest and spawned another
    # analytical.sync_loop() background task that's never cancelled — an
    # unbounded task leak where dozens of concurrent syncs end up fighting
    # over DuckDB's single-writer lock, degrading everything to a crawl after
    # enough uptime. Only the first invocation should actually do this work.
    global _startup_done
    if not _startup_done:
        _startup_done = True
        _maybe_seed_from_topology()
        _maybe_ingest_knowledge_docs()
        asyncio.create_task(analytical.sync_loop())  # warms DuckDB on first iteration
    yield


mcp = MCPServer("memory-mcp", lifespan=_lifespan)

# Tool annotations (MCP spec hints), forwarded by mcp-aggregator. chat-ui's
# approval gate reads them: a destructive or unannotated tool is never offered
# to a model unless an operator approval can authorize it (chat-ui/control.py).
_READ = ToolAnnotations(read_only_hint=True)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False)
_DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True)


# ── Knowledge graph — read ────────────────────────────────────────────────────


@mcp.tool(annotations=_READ)
def get_topology() -> str:
    """Full area → equipment → type tree. Use for Cascade routing decisions."""
    return _dump(graph.get_topology())


@mcp.tool(annotations=_READ)
def get_specialist_context(area_id: str) -> str:
    """Structured specialist context for area_id: equipment, attributes, fault modes, tag bindings, and area notes."""
    rows = graph.get_specialist_context(area_id)
    result = aggregate_specialist_query(rows)
    return _dump(result)


@mcp.tool(annotations=_READ)
@_explain_unknown
def get_equipment_history(equipment_id: str) -> str:
    """Past incidents, observations, and operator decision patterns for one unit.
    equipment_id: the unit's ID or name. An unknown unit is an error."""
    return _dump(graph.get_equipment_history(equipment_id))


@mcp.tool(annotations=_READ)
def get_writable_attributes() -> str:
    """All writable attributes with tag IDs, confirmation requirements, and write limits."""
    return _dump(graph.get_writable_attributes())


@mcp.tool(annotations=_READ)
def get_severity_for_attribute(type_id: str, attr_id: str, condition: str = "") -> str:
    """Runtime severity lookup for a (equipment type, attribute) pair, via FaultMode.severity
    on the graph — replaces static topology.yaml alarm config.
    condition: "below_min" | "above_max" | "" (considers both directions).
    """
    return _dump(graph.get_severity_for_attribute(type_id, attr_id, condition or None))


@mcp.tool(annotations=_READ)
def query_graph(cypher: str) -> str:
    """Read-only Cypher query against LadybugDB. Write keywords (CREATE/MERGE/SET/DELETE) are rejected."""
    return _dump(graph.query_graph(cypher))


# ── Knowledge graph — write ───────────────────────────────────────────────────


@mcp.tool(annotations=_WRITE)
@_explain_unknown
def record_incident(
    session_id: str,
    equipment_id: str,
    diagnosis: str,
    confidence: float,
    status: str,
    fault_mode_id: str = "",
) -> str:
    """Write a diagnostic incident to LadybugDB.
    equipment_id: the unit's ID or name. An unknown unit is an error.
    status: normal | anomaly_detected | fault_detected
    fault_mode_id: optional; links Incident to a FaultMode node.
    """
    incident_id = graph.record_incident(
        session_id,
        equipment_id,
        diagnosis,
        confidence,
        status,
        fault_mode_id or None,
    )
    return _dump({"incident_id": incident_id})


@mcp.tool(annotations=_WRITE)
@_explain_unknown
def record_observation(
    session_id: str,
    equipment_id: str,
    text: str,
    confidence: float,
    specialist: str,
) -> str:
    """Write a specialist observation that should persist across sessions.
    equipment_id: the unit's ID or name. An unknown unit is an error."""
    obs_id = graph.record_observation(
        session_id, equipment_id, text, confidence, specialist
    )
    return _dump({"observation_id": obs_id})


@mcp.tool(annotations=_WRITE)
@_explain_unknown
def link_incident_precedes(
    incident_a_id: str, incident_b_id: str, hours_apart: float
) -> str:
    """Create a PRECEDES relationship between two incidents for causality chain queries."""
    graph.link_incident_precedes(incident_a_id, incident_b_id, hours_apart)
    return _dump({"status": "ok"})


@mcp.tool(annotations=_DESTRUCTIVE)
def seed_discovered_topology(
    facility_id: str,
    facility_name: str,
    instances: list[dict],
) -> str:
    """Bulk-write a topology-builder discovered topology into LadybugDB.
    Called by topology-builder after discovery is confirmed by the operator.
    instances: list of instance dicts from topology-builder infer_topology().
    """
    result = graph.seed_discovered_topology(facility_id, facility_name, instances)
    return _dump(result)


# ── Analytical layer ──────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ)
def run_correlation(sql: str) -> str:
    """SELECT query against DuckDB analytical layer. For long-horizon multi-equipment correlations."""
    return _dump(analytical.run_correlation(sql))


# ── Knowledge / RAG ────────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ)
def query_knowledge(query: str, equipment_id: str = "", top_k: int = 5) -> str:
    """Semantic search over ingested facility documentation (manuals, procedures,
    operating limits, text-layer P&IDs). equipment_id scopes results to docs
    tagged for that equipment instance; "" searches all ingested docs."""
    excerpts = knowledge.query(query, equipment_id=equipment_id or None, top_k=top_k)
    return _dump([dataclasses.asdict(e) for e in excerpts])


@mcp.tool(annotations=_WRITE)
def ingest_knowledge_docs() -> str:
    """Manually trigger a re-scan of the knowledge docs directory. Unchanged
    files (by content hash) are skipped; new or edited files are re-embedded."""
    return _dump(dataclasses.asdict(knowledge.ingest_directory(KNOWLEDGE_DOCS_DIR)))


# ── Specialist memory ─────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ)
def get_specialist_memory(specialist: str) -> str:
    """Read accumulated cross-session memory for a specialist. Call at session start."""
    return specialist_mem.get(specialist)


@mcp.tool(annotations=_WRITE)
def append_specialist_memory(specialist: str, content: str) -> str:
    """Append a timestamped entry to specialist memory. Call at session end with key findings."""
    specialist_mem.append(specialist, content)
    return _dump({"status": "ok"})


if __name__ == "__main__":
    mcp.run(transport="sse", port=PORT)
