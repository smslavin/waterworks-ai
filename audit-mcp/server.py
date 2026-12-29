"""Audit MCP server — query session summaries, action events, and insight reviews.

Reads from and writes to the same metrics.db that chat-ui uses.

Tools
-----
list_incidents        Fault/anomaly sessions in a date or recent window
get_session_summary   Full detail (diagnosis + actions) for one session
query_by_equipment    Sessions that examined, or affected, a specific unit
query_history         Narrative-ready correlated records for a time range
list_pending_reviews  Unresolved operator insight reviews
resolve_review        Approve, reject, or defer a pending review

Environment variables
---------------------
METRICS_DB_PATH  Absolute path to metrics.db
                 (default: ../chat-ui/metrics.db relative to this file)
FASTMCP_PORT     Port to bind (default: 8004)
"""

import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import find_dotenv, load_dotenv
from fieldworks.service_env import check_env_file
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

check_env_file(find_dotenv())  # before load_dotenv: see fieldworks.service_env
load_dotenv()

from fieldworks.service_logging import setup_logging  # noqa: E402

import topology as _topo_loader  # noqa: E402

setup_logging(__file__, "audit_mcp")
logger = logging.getLogger(__name__)

_DB_PATH = os.environ.get(
    "METRICS_DB_PATH",
    os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "chat-ui", "metrics.db")
    ),
)
mcp = MCPServer("audit-mcp")

# Tool annotations (MCP spec hints), forwarded by mcp-aggregator. chat-ui's
# approval gate reads them: a destructive or unannotated tool is never offered
# to a model unless an operator approval can authorize it (chat-ui/control.py).
_READ = ToolAnnotations(read_only_hint=True)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False)
_DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True)


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def _ensure_tables() -> None:
    c = _conn()
    c.execute("""
        CREATE TABLE IF NOT EXISTS insight_reviews (
            id TEXT PRIMARY KEY,
            node_id TEXT NOT NULL,
            category_id TEXT NOT NULL,
            category_label TEXT NOT NULL,
            target TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL,
            resolved_at TEXT,
            resolution TEXT,
            resolver_note TEXT
        )
    """)
    c.commit()
    c.close()


_ensure_tables()


# ── Units ──────────────────────────────────────────────────────────────────────
# Sessions store unit IDs since v3.11.0 and names before that (gh-146). A search
# takes either and finds both; the answers use names, as operators do.


def _load_units() -> list[tuple[str, str]]:
    """(ID, name) of each unit. Without the topology, a search still matches
    what is stored, and the answers show it as stored."""
    try:
        return [(u.id, u.name) for u in _topo_loader.load().equipment_instances]
    except Exception as exc:
        logger.warning("topology not read, so unit IDs and names differ: %s", exc)
        return []


_UNITS = _load_units()
_NAME_OF = {
    key.lower(): name for unit in _UNITS for key, name in ((k, unit[1]) for k in unit)
}

_UNITS_NOTE = (
    "affected_units null means that the session didn't record them. It never "
    "means that the unit was healthy."
)


def _unit_names(stored: str | None) -> list[str]:
    parts = [p.strip() for p in (stored or "").split(",") if p.strip()]
    return list(dict.fromkeys(_NAME_OF.get(p.lower(), p) for p in parts))


def _includes(stored: str | None, unit: str) -> bool:
    wanted = _NAME_OF.get(unit.strip().lower(), unit.strip()).lower()
    return wanted in (name.lower() for name in _unit_names(stored))


def _session(row: sqlite3.Row) -> dict:
    """A session with its units by name."""
    session = dict(row)
    session["equipment"] = ",".join(_unit_names(session["equipment"]))
    # Missing until chat-ui has opened an older metrics.db.
    affected = session.get("affected_units")
    session["affected_units"] = ",".join(_unit_names(affected)) or None
    return session


_BRIEF = (
    "session_id",
    "ts",
    "user_question",
    "equipment",
    "affected_units",
    "status",
    "confidence",
    "mode",
)


def _brief(row: sqlite3.Row) -> dict:
    session = _session(row)
    return {k: session[k] for k in _BRIEF}


def _for_unit(
    sessions: list[dict], unit: str, affected_only: bool
) -> tuple[list[dict], dict]:
    """The sessions that examined `unit`, or only those it was affected in, and
    what the reader must know about the ones left out."""
    examined = [
        s
        for s in sessions
        if _includes(s["equipment"], unit) or _includes(s["affected_units"], unit)
    ]
    extra = {}
    if _UNITS and unit.strip().lower() not in _NAME_OF:
        extra["unknown_unit"] = (
            f"This plant has no unit {unit!r}. Its units: "
            + ", ".join(name for _, name in _UNITS)
        )
    if not affected_only:
        return examined, extra
    unrecorded = sum(
        1
        for s in examined
        if not s["affected_units"] and s["status"] and "Normal" not in s["status"]
    )
    if unrecorded:
        extra["affected_units_not_recorded"] = {
            "sessions": unrecorded,
            "meaning": (
                f"These sessions also examined {unit} and found a problem, but "
                "didn't record on which units. It may have been this one."
            ),
        }
    return [s for s in examined if _includes(s["affected_units"], unit)], extra


# ── Tools ──────────────────────────────────────────────────────────────────────


@mcp.tool(annotations=_READ)
def list_incidents(date: str = "", hours_back: int = 24) -> str:
    """List diagnostic sessions that detected faults or anomalies.

    Args:
        date:       ISO date prefix to filter (e.g. "2026-05-30"). Omit for recent window.
        hours_back: Hours of history to scan when date is omitted (default 24).
    """
    try:
        c = _conn()
        if date:
            rows = c.execute(
                """SELECT * FROM session_summaries
                   WHERE ts LIKE ? AND status NOT LIKE '%Normal%'
                   ORDER BY ts ASC""",
                (f"{date}%",),
            ).fetchall()
        else:
            cutoff = (
                datetime.now(timezone.utc) - timedelta(hours=hours_back)
            ).isoformat()
            rows = c.execute(
                """SELECT * FROM session_summaries
                   WHERE ts >= ? AND status NOT LIKE '%Normal%'
                   ORDER BY ts ASC""",
                (cutoff,),
            ).fetchall()
        incidents = [_brief(r) for r in rows]
        if not incidents:
            return json.dumps(
                {
                    "incidents": [],
                    "message": "No faults or anomalies found in the requested period.",
                }
            )
        return json.dumps(
            {"incidents": incidents, "note": _UNITS_NOTE}, indent=2, default=str
        )
    except Exception as exc:
        return f"Error: {exc}"


@mcp.tool(annotations=_READ)
def get_session_summary(session_id: str) -> str:
    """Get the full diagnostic summary for a single session, including actions taken.

    Args:
        session_id: Session UUID from list_incidents or query_by_equipment.
    """
    try:
        c = _conn()
        row = c.execute(
            "SELECT * FROM session_summaries WHERE session_id = ?", (session_id,)
        ).fetchone()
        if not row:
            return json.dumps({"error": f"Session '{session_id}' not found."})
        summary = _session(row)
        actions = c.execute(
            "SELECT * FROM action_events WHERE session_id = ? ORDER BY ts ASC",
            (session_id,),
        ).fetchall()
        summary["actions"] = [dict(a) for a in actions]
        return json.dumps(summary, indent=2, default=str)
    except Exception as exc:
        return f"Error: {exc}"


@mcp.tool(annotations=_READ)
def query_by_equipment(
    equipment_id: str, hours_back: int = 24, affected_only: bool = False
) -> str:
    """List the diagnostic sessions that examined a specific equipment unit.

    Args:
        equipment_id:  The unit's name or ID, e.g. "RawWater_01".
        hours_back:    Hours of history to scan (default 24).
        affected_only: Only sessions that found a problem on this unit. Sessions
                       that didn't record their affected units are counted apart.
    """
    try:
        c = _conn()
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours_back)).isoformat()
        rows = c.execute(
            "SELECT * FROM session_summaries WHERE ts >= ? ORDER BY ts DESC",
            (cutoff,),
        ).fetchall()
        sessions, extra = _for_unit(
            [_brief(r) for r in rows], equipment_id, affected_only
        )
        answer = {"equipment_id": equipment_id, "sessions": sessions, **extra}
        if sessions:
            answer["note"] = _UNITS_NOTE
        else:
            found = "affected" if affected_only else "examined"
            answer["message"] = (
                f"No session in the last {hours_back} hours is recorded as "
                f"having {found} {equipment_id}."
            )
        return json.dumps(answer, indent=2, default=str)
    except Exception as exc:
        return f"Error: {exc}"


@mcp.tool(annotations=_READ)
def query_history(
    start: str, end: str, equipment: str = "", affected_only: bool = False
) -> str:
    """Return narrative-ready session history for a time range.

    Each session record includes its correlated action events in causal order:
      fault_detected → diagnosis (+ confidence) → action_proposed → operator_decision → outcome

    Args:
        start:         ISO datetime string for range start (e.g. "2026-05-30T00:00:00Z")
        end:           ISO datetime string for range end   (e.g. "2026-05-30T23:59:59Z")
        equipment:     Optional unit name or ID to filter (e.g. "RawWater_01"); omit for all.
        affected_only: With equipment, only sessions that found a problem on that
                       unit. Sessions that didn't record their affected units are
                       counted apart.
    """
    try:
        if affected_only and not equipment:
            return "Error: affected_only needs equipment"
        c = _conn()
        rows = c.execute(
            """SELECT * FROM session_summaries
               WHERE ts BETWEEN ? AND ?
               ORDER BY ts ASC""",
            (start, end),
        ).fetchall()
        records, extra = [_session(r) for r in rows], {}
        if equipment:
            records, extra = _for_unit(records, equipment, affected_only)
        for s in records:
            actions = c.execute(
                "SELECT * FROM action_events WHERE session_id = ? ORDER BY ts ASC",
                (s["session_id"],),
            ).fetchall()
            s["actions"] = [dict(a) for a in actions]

        answer = {
            "range": {"start": start, "end": end},
            "equipment": equipment or "all",
            "sessions": records,
            **extra,
        }
        if records:
            answer["note"] = _UNITS_NOTE
        else:
            answer["message"] = "No sessions found for the requested range."
        return json.dumps(answer, indent=2, default=str)
    except Exception as exc:
        return f"Error: {exc}"


@mcp.tool(annotations=_READ)
def list_pending_reviews(hours_back: int = 168) -> str:
    """List unresolved operator insight reviews pending engineering approval.

    Args:
        hours_back: Window to search (default 168 = 7 days).
    """
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours_back)).isoformat()
        c = _conn()
        rows = c.execute(
            """SELECT id, node_id, category_id, category_label, target, note, created_at
               FROM insight_reviews
               WHERE resolved_at IS NULL AND created_at >= ?
               ORDER BY created_at ASC""",
            (cutoff,),
        ).fetchall()
        reviews = [dict(r) for r in rows]
        if not reviews:
            return json.dumps(
                {
                    "reviews": [],
                    "message": "No pending reviews in the requested window.",
                }
            )
        return json.dumps({"reviews": reviews}, indent=2, default=str)
    except Exception as exc:
        return f"Error: {exc}"


@mcp.tool(annotations=_WRITE)
def resolve_review(review_id: str, resolution: str, resolver_note: str = "") -> str:
    """Resolve a pending insight review.

    Args:
        review_id:     Review UUID from list_pending_reviews.
        resolution:    One of: approved | rejected | deferred
        resolver_note: Optional explanation.
    """
    if resolution not in ("approved", "rejected", "deferred"):
        return json.dumps(
            {
                "error": f"Invalid resolution '{resolution}'. Use: approved | rejected | deferred"
            }
        )
    try:
        now = datetime.now(timezone.utc).isoformat()
        c = _conn()
        result = c.execute(
            """UPDATE insight_reviews
               SET resolved_at = ?, resolution = ?, resolver_note = ?
               WHERE id = ? AND resolved_at IS NULL""",
            (now, resolution, resolver_note or None, review_id),
        )
        c.commit()
        if result.rowcount == 0:
            return json.dumps(
                {"error": f"Review '{review_id}' not found or already resolved."}
            )
        return json.dumps(
            {"status": "ok", "review_id": review_id, "resolution": resolution}
        )
    except Exception as exc:
        return f"Error: {exc}"


if __name__ == "__main__":
    mcp.run(
        transport="sse",
        port=int(
            os.environ.get("AUDIT_MCP_PORT", os.environ.get("FASTMCP_PORT", 8004))
        ),
    )
