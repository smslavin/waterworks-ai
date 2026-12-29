"""Multi-agent diagnostic loop. Fan-out to 4 specialist Haiku agents in parallel,
then synthesize findings with a Sonnet orchestrator. Yields SSE-ready JSON strings."""

import asyncio
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from typing import AsyncIterator

import anthropic

import audit
import control
import metrics
import model_params
import session_store
import trust
from session_units import SessionUnits
import specialist_memory
from tool_dispatch import TOOL_RESULT_MAX_CHARS, ToolCall
import verdict
from claude_loop import (
    _INFLUXDB_BUCKET,
    _PLANT_TOPIC_ROOT,
    _fetch_process_state,
    running_state_for,
)
from mcp_client import call_mcp_tool, list_mcp_tools
from topology import load as _load_topology

from fieldworks.agents import (
    STOPPED_DATA_INSTRUCTION,
    LiveSignals,
    build_specialist_prompt,
    build_specialists as _fw_build_specialists,
    build_orchestrator_system as _fw_build_orchestrator_system,
    cache_system,
    cache_tools,
    specialist_question,
)

logger = logging.getLogger(__name__)


# Hard cap on tool-calling rounds per specialist. Without this, a specialist's
# while-True loop only ends when the model itself decides to stop — nothing
# bounds how many rounds it takes. With 4 specialists per plant and no cap,
# one specialist doing several rounds of investigation (each a real Claude
# round-trip) can push a single plant's diagnose_plant call past the
# enterprise orchestrator's 240s per-plant timeout on its own. This forces
# an early FINDINGS extraction instead, same fallback already used when the
# model ends its turn without ever emitting one.
SPECIALIST_MAX_ROUNDS = 4

SPECIALIST_MODEL = "claude-haiku-4-5"
ORCHESTRATOR_MODEL = "claude-sonnet-5-5"

# Tool name prefixes allowed per specialist. OPC-UA excluded from all specialists.
_MQTT_PREFIXES = ("mqtt__",)
_INFLUXDB_PREFIXES = ("influxdb__",)

# Knowledge/RAG retrieval is equipment-scoped the same way specialists are
# equipment-scoped, so every specialist gets it — not just Historian.
_KNOWLEDGE_TOOL_PREFIXES = ("memory__query_knowledge",)

# Historian is a fixed cross-cutting agent, not generated from topology (it isn't
# scoped to a process area) — fieldworks.agents.build_specialists() only builds
# one specialist per process area, so Historian is defined here directly.
_MEMORY_READ_TOOLS = (
    "memory__run_correlation",
    "memory__get_equipment_history",
    "memory__query_graph",
    "memory__get_topology",
    "memory__get_specialist_context",
    "memory__get_writable_attributes",
    "memory__get_specialist_memory",
)
_HISTORIAN_TOOL_PREFIXES = (
    _INFLUXDB_PREFIXES + _MEMORY_READ_TOOLS + _KNOWLEDGE_TOOL_PREFIXES
)

_HISTORIAN_SYSTEM = """You are the Historian diagnostic specialist for a water treatment plant.

You provide HISTORICAL trend analysis only. Do NOT read live sensor data.

Tools available: InfluxDB for trends, memory__run_correlation for long periods, and
memory__get_equipment_history for past incidents. Do NOT use MQTT tools even if listed.

Available measurements (do NOT call list_measurements — use these directly):
  wtp_process     tags: type, instance, attribute  field: value (float)
                  types: Pump, Clarifier, StorageTank, Dosing, UV
  wtp_fault_events  tags: target  field: mode (string)

You get one message and no reply. Never ask for a time range, a parameter or a
description: choose sensible ones, query, and answer with what you find. "This
problem" with no description means any past problem of that unit.

Your role:
0. If the question names a unit, or asks what happened before, call
   memory__get_equipment_history for each unit concerned
1. Always query InfluxDB for the last hour of the units concerned, also when the
   question is only about the past: your Status needs it. Add longer trends
   relevant to the user's question
2. Look for patterns over the last 1–24 hours depending on the question
3. Identify: gradual drifts, repeated fault events, correlated multi-unit trends,
   or deviations from baseline that live readings alone cannot reveal

── Query efficiency ───────────────────────────────────────────────────────────
Write broad Flux queries that cover multiple units or attributes in one call.
Do NOT issue one query per unit or per attribute — that is wasteful and slow.
Filter by type or measurement to get a wide view, then narrow only if needed.
Aim for 2–3 queries total: one for process trends, one for fault events.

── Flux syntax rules — violations cause 400 errors ──────────────────────────
These are the most common mistakes. Use the VALID form exactly as shown.

  group():
    INVALID: |> group(by: ["instance"])        ← "by:" does not exist in Flux
    VALID:   |> group(columns: ["instance"])

  sort():
    INVALID: |> sort(by: ["_time"])            ← "by:" does not exist in Flux
    VALID:   |> sort(columns: ["_time"], desc: true)

  filter():
    INVALID: r.type == "Pump" || r.type == "Tank"   ← || not valid in Flux
    VALID:   r.type == "Pump" or r.type == "Tank"

  range():
    INVALID: range(start: -24h, stop: -1h)     ← use |> range(start:) then filter by time if needed
    VALID:   range(start: -24h)

  aggregates (mean, sum, etc.):
    Require group() first on tagged data or will error. Prefer last() for
    current-state queries where you just want the most recent value.

  count() / distinct() / schema.* (remove _time — causes parser error):
    INVALID: |> group(columns: ["target"]) |> count()
    INVALID: |> distinct(column: "instance")
    INVALID: schema.tagValues(bucket: "...", tag: "instance")
             — these drop _time; the client raises KeyError: '_time'
    VALID:   |> group(columns: ["target"]) |> last()
             — use last() to get one row per group with _time preserved
    VALID:   |> aggregateWindow(every: 1h, fn: count, createEmpty: false)
             — for time-series event counts with _time intact

Always cite specific time ranges and values. State clearly if no historical
anomaly is found.

── Past incidents (memory__get_equipment_history) ────────────────────────────
Pass one unit's name, such as RawWater_01. It returns the 10 newest incidents that
name the unit, each with a date and the end of the diagnosis.
An incident is a past diagnosis, not a measurement. Give its date, and check whether
its text says this unit was at fault or only mentions it. An empty list means nothing
was recorded, not that nothing happened.

Status is about the unit now, so only the newest trend data decides it. Past
incidents never do, however many or recent: they don't say whether the fault was
fixed. If the newest trend data is normal, Status is Normal, also when the answer to
"has this happened before?" is yes. Report the incidents under Key observations as
"Past incident, <date>: ...", and don't call the fault ongoing.

── DuckDB (run_correlation) vs InfluxDB ──────────────────────────────────────
Use InfluxDB for: recent trends (≤ 7 days), single-unit queries, fault event history.
Use memory__run_correlation for: cross-equipment correlations, window functions,
queries spanning weeks or months.

Note: DuckDB is a materialized copy synced from InfluxDB on a schedule
(default 1 hour, set by DUCKDB_SYNC_INTERVAL). Do not use it for data from
the last hour — query InfluxDB directly for recent values.

Example queries:
  -- Correlation: pressure drops across all pumps vs turbidity spikes (90 days)
  SELECT date_trunc('day', time) AS day,
         AVG(CASE WHEN attribute = 'Pressure' THEN value END) AS avg_pressure,
         AVG(CASE WHEN attribute = 'Turbidity' THEN value END) AS avg_turbidity
  FROM wtp_process
  WHERE time > NOW() - INTERVAL '90 days'
    AND (instance LIKE '%Pump%' OR instance LIKE '%Clarifier%')
  GROUP BY day ORDER BY day

  -- Fault frequency by instance (30 days)
  SELECT target, COUNT(*) AS fault_count
  FROM wtp_fault_events
  WHERE time > NOW() - INTERVAL '30 days'
  GROUP BY target ORDER BY fault_count DESC

DuckDB schema:
  wtp_process(time TIMESTAMPTZ, type VARCHAR, instance VARCHAR, attribute VARCHAR, value DOUBLE)
  wtp_fault_events(time TIMESTAMPTZ, target VARCHAR, mode VARCHAR)"""


def _build_specialists(topology) -> list[dict]:
    """Adapt fieldworks.agents' framework-shaped specialists (area_id/area_name/
    instance_ids/system_prompt) into the shape this fan-out loop needs at
    runtime: tool_prefixes for MQTT/InfluxDB routing, and unit_names using the
    *original* instance display names (e.g. "RawWater_01") rather than
    topology.yaml ids — MQTT/InfluxDB data is keyed by the former.
    """
    specialists = []
    for area in topology.process_areas:
        instances = topology.instances_in_area(area.id)
        specialists.append(
            {
                "name": area.id,
                "label": area.name,
                "unit_names": [i.name for i in instances],
                "tool_prefixes": (
                    _MQTT_PREFIXES + _INFLUXDB_PREFIXES + _KNOWLEDGE_TOOL_PREFIXES
                ),
                "system": build_specialist_prompt(area.id, topology),
            }
        )
    specialists.append(
        {
            "name": "historian",
            "label": "Historian",
            "unit_names": [],
            "tool_prefixes": _HISTORIAN_TOOL_PREFIXES,
            # Area specialists get the FINDINGS instruction from core's
            # build_specialist_prompt(); the Historian's prompt is ours.
            "system": "\n\n".join(
                [
                    _HISTORIAN_SYSTEM,
                    STOPPED_DATA_INSTRUCTION,
                    verdict.FINDINGS_INSTRUCTION,
                ]
            ),
        }
    )
    return specialists


_HISTORIAN_MENTION = (
    "\n\nYou also have a Historian agent available for historical trend analysis"
    " (InfluxDB + DuckDB correlation queries). Historian is not scoped to a"
    " process area — route cross-cutting or long-horizon questions to it."
)

# control-mcp/audit-mcp are app-specific tools fieldworks.agents.
# build_orchestrator_system() has no knowledge of (by design — the framework
# builder only knows about topology-derived specialists). Their usage
# guidance is appended here rather than lost.
_EXECUTION_GUIDANCE = """After the tool confirms operator approval, call control__set_setpoint or
control__clear_fault to execute. Never execute without prior approval. The
execution call MUST use the exact same target/attribute/value you proposed —
the backend only executes calls that match what was approved and refuses
anything else, even a rounded or reworded resubmission."""

_ADVISORY_GUIDANCE = """This plant runs in ADVISORY trust mode: the tool records your recommendation and
shows it to the operator, who makes every change through the plant's own
controls. You have no tool that changes the plant. Never say or imply that a
change was made, approved or scheduled."""

_CONTROL_ACTION_GUIDANCE = """

── Control actions ────────────────────────────────────────────────────────────
If the synthesis reveals a clear fault requiring immediate corrective action,
call the control__propose_action tool. Do this SILENTLY — do not write "I am
proposing an action" or any similar text before the tool call. Just call it.

Writing about a proposed action in text without calling the tool is a protocol
violation. The tool IS the proposal — text is not.

Only propose when evidence is strong; do not propose for Normal status or minor
anomalies.

Tool parameters: description (str), action_type ("setpoint_adjustment"|"fault_clear"),
target (unit name), attribute (required for setpoint_adjustment, e.g. "FlowRate";
omit for fault_clear), value (new value or empty string for fault_clear).

"""

_REVIEW_QUEUE_GUIDANCE = """

── Insight review queue ───────────────────────────────────────────────────────
Operators save insights during node diagnostics. Those flagged requires_review=true
are queued for engineering approval in the insight_reviews table.

audit__list_pending_reviews(hours_back=168) — list unresolved operator insight reviews.
audit__resolve_review(review_id, resolution, resolver_note?) — approve, reject, or defer.
  resolution values: "approved" | "rejected" | "deferred"

Use these when the operator asks about pending reviews, saved insights, or the insight
queue. Do NOT use audit__list_incidents or audit__query_history for this — those query
diagnostic sessions, not the insight review queue."""

# A follow-up goes to Cascade alone, so on those turns it reads the plant
# itself (gh-125). In gh-120's live check, without these, it answered "is flow
# still dropping?" from an old audit record during a real fault, and lowered
# the status. Not mqtt__read_tag: it reads one topic at a time, and a scan
# covers the plant in one call.
_SCAN_TOOL = "mqtt__scan"
_FOLLOW_UP_READ_TOOLS = (_SCAN_TOOL, "influxdb__query")
FOLLOW_UP_MAX_READS = 4

_topology = _load_topology()
SPECIALISTS = _build_specialists(_topology)


def _equipment_reference(topology) -> str:
    """Instances, normal ranges and fault modes per equipment type. The
    Specialists' prompts carry these; Cascade's doesn't."""
    lines = []
    for type_ in topology.equipment_types:
        units = [i.name for i in topology.equipment_instances if i.type_id == type_.id]
        if not units:
            continue
        lines.append(f"{type_.name}: {', '.join(units)}")
        for a in type_.attributes:
            if a.normal_range:
                r = a.normal_range
                lines.append(f"  {a.name}: normal {r.min:g}–{r.max:g} {a.units}")
            elif a.normal_state is not None:
                lines.append(f"  {a.name}: normally {str(a.normal_state).lower()}")
        lines += [f"  Fault [{f.severity}]: {f.description}" for f in type_.fault_modes]
    return "\n".join(lines)


_CASCADE_FOLLOW_UP = verdict.FOLLOW_UP_INSTRUCTION + f"""

── Reading the plant on this turn ─────────────────────────────────────────────
The Specialists do not run on a follow-up turn. If the question depends on
current conditions, read them yourself before answering. Never say a condition
continues, has cleared or has worsened without a scan on this turn. If the
question doesn't depend on them, answer without reading anything.

Current values: call mqtt__scan once. Topics are
{_PLANT_TOPIC_ROOT}/<Type>/<Instance>/<Attribute>. For one unit, pass
topic_pattern "{_PLANT_TOPIC_ROOT}/+/<Instance>/#"; for several units or the whole
plant, pass no arguments. An entry with "stale": true was not published during
the scan: it is an old value, whatever its timestamp says. Never report it as
current.

Trends ("still dropping?", "since when?"): call influxdb__query with this,
changing only the instance and the times:
  from(bucket: "{_INFLUXDB_BUCKET}")
    |> range(start: -30m)
    |> filter(fn: (r) => r._measurement == "wtp_process")
    |> filter(fn: (r) => r.instance == "<Instance>")
    |> aggregateWindow(every: 3m, fn: mean, createEmpty: false)
The newest average covers an unfinished window and lags the plant, so where it
differs from the scan, the scan is right. You need both only when the question
is about a trend; call them together. At most {FOLLOW_UP_MAX_READS} reading calls are allowed.

Your earlier answers used readings taken at the time, which you no longer see.
They were real: a different value now means the plant changed.

Status: before you answer, judge the scan against the reference below as if for
a new diagnosis, and compare the result with the status last reported. If it
differs, better or worse, write the block. One live scan is enough: do not wait
for a second to confirm it, and put any doubt in Confidence. A unit that reports
running but isn't doing its job (a pump with almost no flow) is Fault Detected.

{_equipment_reference(_topology)}

audit__* tools return past sessions, never the current state, however recent.

If the scan fails or returns no live entry for what was asked, say in one
sentence that you can't get live values, and write no FINDINGS or SUMMARY
block: the last reported status stands. If the operator asks for a new
diagnosis, make it from these readings."""


def _orchestrator_system() -> str:
    return (
        _fw_build_orchestrator_system(_fw_build_specialists(_topology), _topology)
        + _HISTORIAN_MENTION
        + _CONTROL_ACTION_GUIDANCE
        + (_ADVISORY_GUIDANCE if trust.advisory() else _EXECUTION_GUIDANCE)
        + _REVIEW_QUEUE_GUIDANCE
    )


_ORCHESTRATOR_SYSTEM = _orchestrator_system()

_SPECIALIST_TOOL_GUIDANCE = """
── Tool selection ─────────────────────────────────────────────────────────────
MQTT: For your initial read of current values, call mqtt__scan once with no
arguments (default pattern "#") — it returns every live topic and its current
value in a single call. Do NOT guess a tag_id and call mqtt__read_tag first —
topic paths are full MQTT paths, not "<Instance>/<Attribute>", so a guessed
tag_id will time out. Use mqtt__read_tag only for a cheap targeted follow-up
once you already have the exact topic string from a scan or discover_tags
call. Do NOT call mqtt__get_topic_tree — it's for topology onboarding, not
runtime queries, and is intentionally expensive.

InfluxDB: Available measurements are wtp_process and wtp_fault_events.
Do NOT call list_measurements — use these directly.

Flux syntax: boolean operators are lowercase — use `or`, `and`, `not`.
Never use uppercase OR / AND / NOT — they are parsed as identifiers and will cause a 400 error."""

_ORCHESTRATOR_TOOL_PREFIXES = ("control__", "audit__")
_ACTION_TIMEOUT = 300  # seconds to wait for operator decision


def _findings(text: str) -> dict | None:
    found = verdict.parse(text)
    return found if found and found["kind"] == "findings" else None


def _parse_findings(text: str) -> tuple[str, float]:
    """Extract (status, confidence) from specialist text. Returns ('Unknown', 0.0) on failure."""
    found = _findings(text)
    if found is None:
        logger.warning("FINDINGS parse failed. tail: %r", text[-300:])
        return "Unknown", 0.0
    return found["status"], found["confidence"]


async def _ensure_findings(
    client: anthropic.AsyncAnthropic,
    model: str,
    full_text: str,
    name: str,
    note: str = "",
) -> str:
    """Force a FINDINGS block onto full_text if it doesn't already have one —
    shared by both the natural end-of-turn case and the max-rounds cutoff.
    `note` is LiveSignals.specialist_note(): this call sees none of the readings."""
    if _findings(full_text):
        return full_text
    try:
        extr = await client.messages.create(
            model=model,
            max_tokens=256,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Based on this diagnostic analysis, complete the FINDINGS block.\n"
                        f"Required format:\n{verdict.FINDINGS_BLOCK}\n\n"
                        + (f"{note}\n\n" if note else "")
                        + f"Analysis:\n{full_text[-800:]}"
                    ),
                },
                {"role": "assistant", "content": "FINDINGS:\nStatus:"},
            ],
        )
        if extr.content:
            full_text += "\nFINDINGS:\nStatus:" + extr.content[0].text
    except Exception as exc:
        logger.warning("FINDINGS extraction failed for %s: %s", name, exc)
    return full_text


def _filter_tools(all_tools: list[dict], prefixes: tuple[str, ...]) -> list[dict]:
    return [
        t
        for t in control.offered_to_models(all_tools)
        if any(t["name"].startswith(p) for p in prefixes)
    ]


def _find_specialist_for_instance(instance_id: str) -> dict | None:
    """Return the specialist config whose unit_names contains instance_id, or None."""
    for spec in SPECIALISTS:
        if instance_id in spec.get("unit_names", []):
            return spec
    return None


def _affected_units(
    session_id: str, specialist: str, named: list[str] | None
) -> list[str]:
    """The names of this specialist's units that its finding lists as affected
    (gh-141). A model may write a unit's name or its topology.yaml ID."""
    known = {
        key.lower(): unit.name
        for unit in _topology.instances_in_area(specialist)
        for key in (unit.id, unit.name)
    }
    if not known:  # the Historian covers no area
        return []
    for name in named or []:
        if name.lower() not in known:
            logger.warning(
                "Session %s: the %s specialist has no unit %r, so its finding "
                "isn't recorded there",
                session_id,
                specialist,
                name,
            )
    found = [known[n.lower()] for n in named or [] if n.lower() in known]
    return list(dict.fromkeys(found))


async def _record_incidents(
    session_id: str, units: list[str], status: str, confidence: float, text: str
) -> None:
    """Save the diagnosis to the history of each affected unit. Never raises: a
    diagnosis doesn't depend on its record."""
    for unit in units:
        try:
            result = await call_mcp_tool(
                "memory__record_incident",
                {
                    "session_id": session_id,
                    "equipment_id": unit,
                    "diagnosis": text[-500:],
                    "confidence": confidence,
                    "status": status.lower().replace(" ", "_"),
                    "fault_mode_id": "",
                },
            )
        except Exception as exc:
            result = f"Error: {exc}"
        if result.startswith("Error"):
            logger.error(
                "Session %s: incident on %s not recorded: %s", session_id, unit, result
            )


async def _run_specialist(
    config: dict,
    query: str,
    client: anthropic.AsyncAnthropic,
    all_tools: list[dict],
    session_id: str,
    model: str,
    queue: asyncio.Queue,
    session_units: SessionUnits,
    running_state: str = "",
    cascade_id: str | None = None,
    signals: LiveSignals | None = None,
) -> None:
    name = config["name"]
    start = time.monotonic()
    tools = _filter_tools(all_tools, config["tool_prefixes"])
    api_tools = cache_tools(tools)

    has_mqtt = any(p in config["tool_prefixes"] for p in _MQTT_PREFIXES)
    system_text = config["system"] + (_SPECIALIST_TOOL_GUIDANCE if has_mqtt else "")
    if running_state:
        system_text += f"\n\nCurrent running state: {running_state}"

    # ── Inject the specialist's memory, newest entries that fit ───────────────
    try:
        mem_content = await call_mcp_tool(
            "memory__get_specialist_memory", {"specialist": name}
        )
        if mem_content.startswith("Error"):
            mem_content = ""
        if mem_content := specialist_memory.for_prompt(mem_content, name):
            system_text = (
                "── Accumulated knowledge from prior sessions ──────────────────\n"
                + mem_content
                + "\n\n"
                + system_text
            )
    except Exception:
        pass  # memory-mcp unavailable — degrade gracefully

    # Without its part spelled out, a specialist asked about another area's unit
    # reports that unit's fault, or misses one of its own (fieldworks-core#70).
    asked = (
        specialist_question(query, name, _topology) if config["unit_names"] else query
    )
    conv = [
        {
            "role": "user",
            "content": f"{asked}\n\nEnd your response with the FINDINGS block as instructed.",
        }
    ]
    if signals is None:
        signals = LiveSignals(_topology)
    full_text = ""
    input_tokens = output_tokens = 0
    cache_creation_input_tokens = cache_read_input_tokens = 0
    tool_call_count = error_count = 0
    after_tool_call = False  # track turns so paragraph breaks are inserted

    await queue.put({"type": "specialist_start", "specialist": name})

    try:
        round_num = 0
        while True:
            round_num += 1
            kwargs: dict = dict(
                model=SPECIALIST_MODEL,
                max_tokens=8192,
                system=cache_system(system_text),
                messages=conv,
            )
            if api_tools:
                kwargs["tools"] = api_tools
            kwargs.update(model_params.request_params(SPECIALIST_MODEL, effort="low"))

            async with client.beta.messages.stream(**kwargs) as stream:
                first_chunk = True
                async for text in stream.text_stream:
                    if first_chunk and after_tool_call and text.strip():
                        full_text += "\n\n"
                        after_tool_call = False
                    full_text += text
                    if first_chunk and text.strip():
                        first_chunk = False

                final = await stream.get_final_message()

            input_tokens += final.usage.input_tokens
            output_tokens += final.usage.output_tokens
            cache_creation_input_tokens += final.usage.cache_creation_input_tokens or 0
            cache_read_input_tokens += final.usage.cache_read_input_tokens or 0

            if final.stop_reason == "end_turn":
                full_text = await _ensure_findings(
                    client,
                    SPECIALIST_MODEL,
                    full_text,
                    name,
                    signals.specialist_note(name),
                )
                break

            if final.stop_reason == "tool_use" and round_num >= SPECIALIST_MAX_ROUNDS:
                logger.warning(
                    "Specialist %s hit SPECIALIST_MAX_ROUNDS (%d) — forcing conclusion",
                    name,
                    SPECIALIST_MAX_ROUNDS,
                )
                full_text = await _ensure_findings(
                    client,
                    SPECIALIST_MODEL,
                    full_text,
                    name,
                    signals.specialist_note(name),
                )
                break

            if final.stop_reason == "tool_use":
                assistant_content = model_params.assistant_turn(final.content)

                tool_results = []
                for block in final.content:
                    if block.type != "tool_use":
                        continue
                    tool_call_count += 1
                    args = dict(block.input)
                    audit.log(
                        "tool_call",
                        session_id=session_id,
                        tool=block.name,
                        args=args,
                        specialist=name,
                    )
                    await queue.put(
                        {
                            "type": "tool_call",
                            "tool": block.name,
                            "args": args,
                            "specialist": name,
                        }
                    )

                    result = await call_mcp_tool(block.name, args)
                    if result.startswith("Error"):
                        error_count += 1

                    audit.log(
                        "tool_result",
                        session_id=session_id,
                        tool=block.name,
                        result=result,
                        specialist=name,
                    )
                    await queue.put(
                        {
                            "type": "tool_result",
                            "tool": block.name,
                            "result": result,
                            "specialist": name,
                        }
                    )

                    signals.see(result)
                    session_units.see(block.name, args, result)
                    stored = (
                        result
                        if len(result) <= TOOL_RESULT_MAX_CHARS
                        else result[:TOOL_RESULT_MAX_CHARS] + "\n[truncated]"
                    )
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": stored,
                        }
                    )

                if note := signals.specialist_note(name):
                    tool_results.append({"type": "text", "text": note})
                conv = conv + [
                    {"role": "assistant", "content": assistant_content},
                    {"role": "user", "content": tool_results},
                ]
                after_tool_call = True
                continue

            break

    except Exception as exc:
        error_count += 1
        logger.error("Specialist %s failed: %s", name, exc)
        full_text = f"Specialist encountered an error: {model_params.error_text(exc)}"

    status, confidence = _parse_findings(full_text)
    if status == "Unknown" and full_text and "error" not in full_text.lower():
        logger.warning("Specialist %s: FINDINGS block missing or malformed", name)

    found = _findings(full_text)
    units = _affected_units(session_id, name, found["units"] if found else None)
    if status not in ("Normal", "Unknown"):
        session_units.affect_units(units)

    # ── Record incident to LadybugDB ──────────────────────────────────────────
    if status not in ("Normal", "Unknown"):
        if config["unit_names"] and not units:
            logger.warning(
                "Session %s: the %s finding (%s) lists no affected units, so no "
                "incident is recorded",
                session_id,
                name,
                status,
            )
        await _record_incidents(session_id, units, status, confidence, full_text)

    latency_ms = int((time.monotonic() - start) * 1000)
    metrics.log_turn(
        session_id=session_id,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        tool_call_count=tool_call_count,
        error_count=error_count,
        latency_ms=latency_ms,
        context_pressure=None,
        user_message=query,
        specialist=name,
        specialist_status=status,
        specialist_confidence=confidence,
        cascade_id=cascade_id,
        cache_creation_input_tokens=cache_creation_input_tokens,
        cache_read_input_tokens=cache_read_input_tokens,
    )

    await queue.put(
        {
            "type": "specialist_done",
            "specialist": name,
            "status": status,
            "confidence": confidence,
            "units": units,
            "text": full_text,
        }
    )
    await queue.put(None)  # sentinel — this specialist is done


class _LiveReads:
    """Cascade's reading calls on a follow-up turn: caps them, and notes
    whether a scan returned a value the plant published while it watched.

    Wraps call_mcp_tool for ToolCall, so everything else (control and audit
    calls) passes straight through and the cap can't interrupt an approval.
    """

    def __init__(self):
        self.live = False
        self._reads = 0

    async def call(self, name: str, args: dict) -> str:
        if name not in _FOLLOW_UP_READ_TOOLS:
            return await call_mcp_tool(name, args)
        if self._reads >= FOLLOW_UP_MAX_READS:
            return (
                f"Error: the limit of {FOLLOW_UP_MAX_READS} reading calls for this "
                "question is reached. Answer from what you have already read."
            )
        self._reads += 1
        result = await call_mcp_tool(name, args)
        if name == _SCAN_TOOL and _has_live_value(result):
            self.live = True
        return result


def _has_live_value(scan: str) -> bool:
    """Whether a scan result holds a live process value. Topics under
    <root>/Events/ are notices, not values."""
    try:
        return any(
            e["stale"] is False
            and e.get("quality") != "bad"
            and "/Events/" not in e["topic"]
            for e in json.loads(scan)["entries"]
        )
    except (ValueError, KeyError, TypeError):
        return False


@dataclass
class _CascadeRun:
    """What one Cascade turn produced, filled in by _cascade_rounds."""

    units: SessionUnits
    text: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    tool_call_count: int = 0


_ACTION_KEYWORDS = (
    "propose",
    "control action",
    "corrective action",
    "clear fault",
    "set_setpoint",
)


async def _cascade_rounds(
    conv: list[dict],
    all_tools: list[dict],
    client,
    session_id: str,
    run: _CascadeRun,
    *,
    reads: _LiveReads | None = None,
) -> AsyncIterator[str]:
    """Run Cascade's model/tool rounds until it ends its turn.

    Shared by the synthesis after specialist fan-out and the follow-up path,
    which used to carry separate copies (gh-24). Tool calls go through
    tool_dispatch.ToolCall, which owns the approval intercept.

    `reads` is set on a follow-up turn: Cascade gets the reading tools and the
    follow-up instruction.
    """
    tools = _filter_tools(all_tools, _ORCHESTRATOR_TOOL_PREFIXES)
    if reads:
        # By full name: a prefix would let in the rest of mqtt__/influxdb__.
        tools += [
            t
            for t in _filter_tools(all_tools, _FOLLOW_UP_READ_TOOLS)
            if t["name"] in _FOLLOW_UP_READ_TOOLS
        ]
    api_tools = cache_tools(tools)
    system = cache_system(_ORCHESTRATOR_SYSTEM)
    if reads:
        # A second cached block: the text is the same on every follow-up.
        system += cache_system(_CASCADE_FOLLOW_UP)
    while True:
        kwargs: dict = dict(
            model=ORCHESTRATOR_MODEL,
            max_tokens=4096,
            system=system,
            messages=conv,
        )
        if api_tools:
            kwargs["tools"] = api_tools
        kwargs.update(model_params.request_params(ORCHESTRATOR_MODEL, effort="medium"))

        async with client.beta.messages.stream(**kwargs) as stream:
            async for text in model_params.visible_text(stream):
                run.text += text
                yield json.dumps({"type": "text", "text": text})
            final = await stream.get_final_message()

        run.input_tokens += final.usage.input_tokens
        run.output_tokens += final.usage.output_tokens
        run.cache_creation_input_tokens += final.usage.cache_creation_input_tokens or 0
        run.cache_read_input_tokens += final.usage.cache_read_input_tokens or 0

        if refusal := model_params.refusal_message(final):
            yield json.dumps({"type": "error", "error": refusal})
            return

        tool_uses = [b for b in final.content if b.type == "tool_use"]
        if final.stop_reason != "tool_use" or not tool_uses:
            if any(kw in run.text.lower() for kw in _ACTION_KEYWORDS):
                logger.warning(
                    "Orchestrator end_turn with action language but no tool call — text tail: %r",
                    run.text[-200:],
                )
            return

        assistant_content = model_params.assistant_turn(final.content)

        tool_results = []
        for block in tool_uses:
            run.tool_call_count += 1
            call = ToolCall(
                block.name,
                dict(block.input),
                session_id=session_id,
                call_tool=reads.call if reads else call_mcp_tool,
                action_timeout=_ACTION_TIMEOUT,
                audit_fields={"specialist": "orchestrator"},
            )
            async for event in call.events():
                yield json.dumps(event)
            run.units.see(call.name, call.args, call.result)
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": call.for_history(),
                }
            )

        conv = conv + [
            {"role": "assistant", "content": assistant_content},
            {"role": "user", "content": tool_results},
        ]


def _log_cascade_turn(
    run: _CascadeRun,
    *,
    session_id: str,
    user_message: str,
    cascade_id: str | None,
    started: float,
) -> None:
    metrics.log_turn(
        session_id=session_id,
        model=ORCHESTRATOR_MODEL,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        tool_call_count=run.tool_call_count,
        error_count=0,
        latency_ms=int((time.monotonic() - started) * 1000),
        context_pressure=None,
        user_message=user_message,
        specialist="orchestrator",
        cascade_id=cascade_id,
        cache_creation_input_tokens=run.cache_creation_input_tokens,
        cache_read_input_tokens=run.cache_read_input_tokens,
    )


async def _run_cascade_only(
    messages: list[dict],
    user_message: str,
    all_tools: list[dict],
    client,
    session_id: str,
    start_ts: float,
    cascade_id: str | None,
) -> AsyncIterator[str]:
    """Run Cascade alone on a follow-up question, without specialist fan-out.

    A verdict counts only once a scan on this turn has returned a live value.
    Until then annotate() holds it back from the panel, and the session records
    no status (gh-125).
    """
    yield json.dumps({"type": "synthesis_start"})
    yield json.dumps({"type": verdict.HOLD})

    # Full conversation history — Cascade sees all prior turns and the new message
    conv = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
        if m["role"] in ("user", "assistant")
    ]
    run = _CascadeRun(SessionUnits(_topology))
    reads = _LiveReads()
    held = True
    try:
        async for chunk in _cascade_rounds(
            conv, all_tools, client, session_id, run, reads=reads
        ):
            yield chunk
            if held and reads.live:
                held = False
                yield json.dumps({"type": verdict.RELEASE})
    except Exception as exc:
        logger.exception("Cascade-only stream error: %s", exc)
        yield json.dumps({"type": "error", "error": model_params.error_text(exc)})

    _log_cascade_turn(
        run,
        session_id=session_id,
        user_message=user_message,
        cascade_id=cascade_id,
        started=start_ts,
    )
    status, confidence = session_store.follow_up_status(run.text)
    if status and held:
        logger.warning("Follow-up verdict %r ignored: no live reading", status)
        status = confidence = None
    elif not held:
        run.units.affect(verdict.parse(run.text))
    session_store.log_session_summary(
        session_id=session_id,
        user_question=user_message,
        equipment=run.units.examined,
        affected_units=run.units.affected,
        diagnosis=run.text,
        status=status,
        confidence=confidence,
        mode="multi-followup",
    )
    yield json.dumps(
        {
            "type": "done",
            "input_tokens": run.input_tokens,
            "output_tokens": run.output_tokens,
            "latency_ms": int((time.monotonic() - start_ts) * 1000),
        }
    )


async def run_multi_agent(
    messages: list[dict],
    model: str,
    *,
    api_key: str | None = None,
    scope_instance_id: str | None = None,
    include_orchestrator: bool = True,
    cascade_id: str | None = None,
    **kwargs,
) -> AsyncIterator[str]:
    session_id = str(uuid.uuid4())
    start_ts = time.monotonic()

    user_message = next(
        (m["content"] for m in reversed(messages) if m["role"] == "user"), ""
    )
    audit.log(
        "session_start",
        session_id=session_id,
        model=f"multi/{model}",
        user_message=user_message,
    )

    client = anthropic.AsyncAnthropic(api_key=api_key)
    all_tools = await list_mcp_tools()

    # ── Follow-up detection: skip specialist fan-out, route straight to Cascade ──
    if verdict.is_follow_up(messages) and include_orchestrator:
        async for chunk in _run_cascade_only(
            messages, user_message, all_tools, client, session_id, start_ts, cascade_id
        ):
            yield chunk
        return

    await _fetch_process_state()  # warm the cache and populate _unit_running before fan-out

    # ── Scope specialists (reactive uses one; interactive uses all) ────────────
    if scope_instance_id:
        scoped = _find_specialist_for_instance(scope_instance_id)
        active_specialists = [scoped] if scoped else SPECIALISTS
    else:
        active_specialists = SPECIALISTS

    # ── Fan-out: specialists run in parallel ───────────────────────────────────
    queue = asyncio.Queue()
    session_units = SessionUnits(_topology)
    signals = LiveSignals(_topology)

    tasks = [
        asyncio.create_task(
            _run_specialist(
                spec,
                user_message,
                client,
                all_tools,
                session_id,
                SPECIALIST_MODEL,
                queue,
                session_units,
                running_state=running_state_for(spec["unit_names"]),
                cascade_id=cascade_id,
                signals=signals,
            )
        )
        for spec in active_specialists
    ]

    findings: dict[str, dict] = {}
    done_count = 0

    while done_count < len(active_specialists):
        event = await queue.get()
        if event is None:
            done_count += 1
            continue
        if event["type"] == "specialist_done":
            findings[event["specialist"]] = event
        yield json.dumps(event)

    await asyncio.gather(*tasks, return_exceptions=True)

    # ── Warning tier: return specialist text directly, skip orchestrator ───────
    if not include_orchestrator:
        text = "\n\n".join(
            findings.get(s["name"], {}).get("text", "")
            for s in active_specialists
            if findings.get(s["name"], {}).get("text")
        )
        if text:
            # Deduplicate FINDINGS blocks — keep only the last one
            findings_positions = [m.start() for m in re.finditer(r"\nFINDINGS:", text)]
            if len(findings_positions) > 1:
                text = text[: findings_positions[0]] + text[findings_positions[-1] :]
            yield json.dumps({"type": "text", "text": text})
        yield json.dumps(
            {
                "type": "done",
                "input_tokens": 0,
                "output_tokens": 0,
                "latency_ms": int((time.monotonic() - start_ts) * 1000),
            }
        )
        return

    # ── Synthesis ──────────────────────────────────────────────────────────────
    yield json.dumps({"type": "synthesis_start"})

    findings_text = "\n\n".join(
        f"=== {spec['label']} Agent ===\n"
        + findings.get(spec["name"], {}).get("text", "[No findings received]")
        for spec in active_specialists
    )
    orchestrator_user = (
        f"User question: {user_message}\n\n" f"Specialist findings:\n\n{findings_text}"
    )
    synthesis_note = signals.orchestrator_note()
    if synthesis_note:
        orchestrator_user += f"\n\n{synthesis_note}"

    orch_start = time.monotonic()
    # Thread prior conversation history into Cascade so follow-up questions
    # have full context. On a fresh open, messages[:-1] is empty and this is
    # equivalent to the old single-turn start.
    prior_turns = [
        {"role": m["role"], "content": m["content"]}
        for m in messages[:-1]
        if m["role"] in ("user", "assistant")
    ]
    orch_conv = prior_turns + [{"role": "user", "content": orchestrator_user}]
    run = _CascadeRun(session_units)

    try:
        async for chunk in _cascade_rounds(
            orch_conv, all_tools, client, session_id, run
        ):
            yield chunk

        text_content = run.text
        audit.log("response", session_id=session_id, text=text_content)

        # Write session summary for compliance audit trail
        _statuses = [
            f.get("status", "Unknown")
            for f in findings.values()
            if f.get("status") not in ("Unknown", "Error", None)
        ]
        # Cascade can find a problem across areas that no specialist reported
        # (gh-159). One it plays down stays: the worst status is saved.
        concluded = verdict.parse(text_content)
        if concluded:
            _statuses.append(concluded["status"])
        _confs = [
            f.get("confidence", 0.0)
            for f in findings.values()
            if isinstance(f.get("confidence"), (int, float))
            and f.get("confidence", 0) > 0
        ]
        overall_status = (
            "Fault Detected"
            if any("Fault" in s for s in _statuses)
            else (
                "Anomaly Detected"
                if any("Anomaly" in s for s in _statuses)
                else "Normal" if _statuses else "Unknown"
            )
        )
        # Except with old readings: the worst finding may describe a unit whose
        # data has since stopped, so record what Cascade concluded.
        if synthesis_note and concluded:
            overall_status = concluded["status"]
        session_units.affect(concluded)
        avg_confidence = round(sum(_confs) / len(_confs), 3) if _confs else None
        session_store.log_session_summary(
            session_id=session_id,
            user_question=user_message,
            equipment=session_units.examined,
            affected_units=session_units.affected,
            diagnosis=text_content,
            status=overall_status,
            confidence=avg_confidence,
            mode="multi",
        )

    except Exception as exc:
        logger.exception("Orchestrator failed")
        yield json.dumps({"type": "error", "error": model_params.error_text(exc)})

    _log_cascade_turn(
        run,
        session_id=session_id,
        user_message=user_message,
        cascade_id=cascade_id,
        started=orch_start,
    )

    total_latency_ms = int((time.monotonic() - start_ts) * 1000)
    yield json.dumps(
        {
            "type": "done",
            "input_tokens": run.input_tokens,
            "output_tokens": run.output_tokens,
            "latency_ms": total_latency_ms,
        }
    )
