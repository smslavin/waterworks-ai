"""Session summary and action event storage for the compliance audit trail.

Both tables live in metrics.db alongside the existing turns table so all
persistent state stays in one place.
"""

import logging
import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import verdict
from fieldworks.trust.identity import check_approver
from topology import load as _load_topology

_DB_PATH = os.environ.get(
    "METRICS_DB_PATH",
    os.path.join(os.path.dirname(__file__), "metrics.db"),
)
# Each plant is a fully independent process group (see M10 Phase 0) — site_id is
# sourced from this env var at write time, not read from topology.yaml, so it
# stays correct even if topology.yaml is swapped without restarting the process.
_SITE_ID = os.environ.get("SITE_ID", "wtp")
_lock = threading.Lock()
logger = logging.getLogger(__name__)

# Built from this plant's own topology.yaml (TOPOLOGY_FILE for an M10
# second plant), not from one plant's instance names: a hardcoded list gave
# every session summary at a plant with other equipment `equipment: ""`.
_topology = _load_topology()


def _equipment_re(topology) -> re.Pattern:
    names = sorted(
        (i.name for i in topology.equipment_instances), key=len, reverse=True
    )
    return re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b")


def _fault_mode_re(topology) -> re.Pattern:
    """Matches any declared fault mode's name, written with spaces,
    underscores or hyphens ("run status fault", "run-status fault")."""
    phrases = {
        r"[\s_-]+".join(map(re.escape, f.name.lower().split()))
        for eq_type in topology.equipment_types
        for f in eq_type.fault_modes
    }
    return re.compile(r"\b(?:" + "|".join(sorted(phrases)) + r")\b")


_EQUIP_RE = _equipment_re(_topology)
_FAULT_MODE_RE = _fault_mode_re(_topology)

# Keyword fallback for a response with no FINDINGS/SUMMARY block. The
# confidences only mark these as guesses, below what a block would state.
_FAULT_WORDS = ("fault detected", "fault condition")
_ANOMALY_WORDS = (
    "anomaly",
    "abnormal",
    "irregular",
    "out of range",
    "concern",
    "elevated",
    "below threshold",
)
_HEURISTIC_CONFIDENCE = {"Fault Detected": 0.7, "Anomaly Detected": 0.6, "Normal": 0.8}


# ── Equipment extraction ───────────────────────────────────────────────────────


def extract_equipment(tool_calls: list[tuple[str, dict]]) -> list[str]:
    """Scan tool call args for equipment instance IDs (e.g. RawWater_01)."""
    found: set[str] = set()
    for _name, args in tool_calls:
        for v in args.values():
            if isinstance(v, str):
                found.update(_EQUIP_RE.findall(v))
    return sorted(found)


def extract_status_single(text: str) -> tuple[str, float | None]:
    """Status/confidence of a free-form response: from its FINDINGS or
    SUMMARY block when it has one, otherwise by keyword heuristic."""
    block = verdict.parse(text)
    if block is not None:
        return block["status"], block["confidence"]
    t = text.lower()
    if any(w in t for w in _FAULT_WORDS) or _FAULT_MODE_RE.search(t):
        status = "Fault Detected"
    elif any(w in t for w in _ANOMALY_WORDS):
        status = "Anomaly Detected"
    else:
        status = "Normal"
    return status, _HEURISTIC_CONFIDENCE[status]


def follow_up_status(text: str) -> tuple[str | None, float | None]:
    """Status/confidence of a follow-up turn: its verdict block's, or None
    when it has none. Not guessed, and not "Unknown", which means a diagnosis
    that failed and which audit-mcp lists as an incident (gh-120)."""
    block = verdict.parse(text)
    return (block["status"], block["confidence"]) if block else (None, None)


# ── DB helpers ─────────────────────────────────────────────────────────────────


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def _add_column_if_missing(
    c: sqlite3.Connection, table: str, column: str, ddl: str
) -> None:
    """CREATE TABLE IF NOT EXISTS doesn't retroactively add columns to a table
    that already exists from before this column was introduced — ALTER TABLE
    is the only way to migrate a pre-existing metrics.db in place."""
    cols = {
        row["name"] for row in c.execute(f"PRAGMA table_info({table})")
    }  # nosec B608
    if column not in cols:
        c.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")  # nosec B608


def _drop_column_if_present(c: sqlite3.Connection, table: str, column: str) -> None:
    """The inverse of _add_column_if_missing, for a column whose constraints
    turned out to be wrong (operator_id's hardcoded fake default) rather than
    just missing. Needs SQLite >= 3.35 (2021) for DROP COLUMN; skips with a
    warning on anything older rather than failing startup over it."""
    cols = {
        row["name"] for row in c.execute(f"PRAGMA table_info({table})")
    }  # nosec B608
    if column in cols:
        try:
            c.execute(f"ALTER TABLE {table} DROP COLUMN {column}")  # nosec B608
        except sqlite3.OperationalError as exc:
            logger.warning(
                "Could not drop stale column %s.%s (SQLite may be older than "
                "3.35): %s",
                table,
                column,
                exc,
            )


def _column_default(c: sqlite3.Connection, table: str, column: str) -> str | None:
    for row in c.execute(f"PRAGMA table_info({table})"):  # nosec B608
        if row["name"] == column:
            return row["dflt_value"]
    return None


def _init_db() -> None:
    with _lock, _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS session_summaries (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                ts            TEXT    NOT NULL,
                session_id    TEXT    NOT NULL UNIQUE,
                user_question TEXT,
                equipment     TEXT,
                diagnosis     TEXT,
                status        TEXT,
                confidence    REAL,
                mode          TEXT,
                site_id       TEXT    NOT NULL DEFAULT 'wtp'
            );
            CREATE TABLE IF NOT EXISTS action_events (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                ts           TEXT    NOT NULL,
                action_id    TEXT,
                session_id   TEXT    NOT NULL,
                action_type  TEXT,
                target       TEXT,
                value        TEXT,
                description  TEXT,
                decision     TEXT,
                outcome      TEXT    DEFAULT 'pending',
                site_id      TEXT    NOT NULL DEFAULT 'wtp',
                operator_id  TEXT,
                auth_method  TEXT
            );
            CREATE TABLE IF NOT EXISTS plant_status (
                site_id              TEXT PRIMARY KEY,
                status_level         TEXT,
                level_updated_at     TEXT,
                narrative            TEXT,
                narrative_updated_at TEXT
            );
        """)
        _add_column_if_missing(
            c, "session_summaries", "site_id", "site_id TEXT NOT NULL DEFAULT 'wtp'"
        )
        _add_column_if_missing(
            c, "action_events", "site_id", "site_id TEXT NOT NULL DEFAULT 'wtp'"
        )
        _add_column_if_missing(c, "action_events", "action_id", "action_id TEXT")
        # The original operator_id was NOT NULL DEFAULT 'operator_01', a
        # placeholder person on every row. Drop that column only, then add
        # the honest one (gh-82): NULL until someone decides.
        if _column_default(c, "action_events", "operator_id") == "'operator_01'":
            _drop_column_if_present(c, "action_events", "operator_id")
        _add_column_if_missing(c, "action_events", "operator_id", "operator_id TEXT")
        _add_column_if_missing(c, "action_events", "auth_method", "auth_method TEXT")
        c.commit()


# ── Write functions ────────────────────────────────────────────────────────────


def log_session_summary(
    *,
    session_id: str,
    user_question: str,
    equipment: list[str],
    diagnosis: str,
    status: str | None,
    confidence: float | None,
    mode: str = "single",
) -> None:
    try:
        with _lock, _conn() as c:
            c.execute(
                """INSERT OR REPLACE INTO session_summaries
                   (ts, session_id, user_question, equipment, diagnosis, status, confidence, mode, site_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    datetime.now(timezone.utc).isoformat(),
                    session_id,
                    (user_question or "")[:500],
                    ",".join(equipment),
                    (diagnosis or "")[:2000],
                    status,
                    confidence,
                    mode,
                    _SITE_ID,
                ),
            )
            c.commit()
    except Exception as exc:
        logger.warning("session_summary write failed: %s", exc)


def log_action_proposed(
    *,
    action_id: str,
    session_id: str,
    action_type: str,
    target: str,
    value: str,
    description: str,
) -> None:
    """Insert the action_events row at PROPOSAL time, not decision time — a
    row this early has no decision yet, but it exists, which is the point:
    previously nothing was written until the operator's Future resolved, so
    a restart (or a disconnected SSE client tearing down the generator)
    while awaiting left the proposal with no record at all, despite
    the rule (CLAUDE.md, docs/ARCHITECTURE.md) that denial has parity with
    approval in action_events.
    log_action_decision/log_action_outcome update this same row in place."""
    try:
        with _lock, _conn() as c:
            c.execute(
                """INSERT INTO action_events
                   (ts, action_id, session_id, action_type, target, value,
                    description, decision, outcome, site_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 'pending', ?)""",
                (
                    datetime.now(timezone.utc).isoformat(),
                    action_id,
                    session_id,
                    action_type,
                    target,
                    value,
                    description,
                    _SITE_ID,
                ),
            )
            c.commit()
    except Exception as exc:
        logger.warning("action_event (proposed) write failed: %s", exc)


def log_action_decision(
    *,
    action_id: str,
    decision: str,
    operator_id: str | None = None,
    auth_method: str | None = None,
) -> None:
    """Record the operator's decision on a previously-proposed action. A
    denial also settles outcome='not_executed' immediately — nothing will
    execute after a denial. An approval leaves outcome='pending' for
    log_action_outcome to fill in once (if) the execution tool actually
    runs — 'approved' alone doesn't mean it happened.

    operator_id/auth_method name who decided (auth.approver()); a timeout
    has no one, so it passes neither. Given, they must pass fieldworks-core's
    check_approver (spec Part III), which raises before anything is written."""
    if operator_id is not None or auth_method is not None:
        check_approver(
            decision=decision,
            operator_id=operator_id or "",
            auth_method=auth_method or "",
        )
    try:
        with _lock, _conn() as c:
            if decision == "approved":
                c.execute(
                    """UPDATE action_events
                       SET decision = ?, operator_id = ?, auth_method = ?
                       WHERE action_id = ?""",
                    (decision, operator_id, auth_method, action_id),
                )
            else:
                c.execute(
                    """UPDATE action_events
                       SET decision = ?, outcome = 'not_executed',
                           operator_id = ?, auth_method = ?
                       WHERE action_id = ?""",
                    (decision, operator_id, auth_method, action_id),
                )
            c.commit()
    except Exception as exc:
        logger.warning("action_event (decision) write failed: %s", exc)


def log_action_outcome(*, action_id: str, outcome: str) -> None:
    """Record the actual result of executing an approved action ('ok' or
    'failed: <error>'). Only called after a real execution attempt — a
    denial or a refused (ungranted) execution call never reaches here."""
    try:
        with _lock, _conn() as c:
            c.execute(
                "UPDATE action_events SET outcome = ? WHERE action_id = ?",
                (outcome, action_id),
            )
            c.commit()
    except Exception as exc:
        logger.warning("action_event (outcome) write failed: %s", exc)


def recover_abandoned_actions() -> int:
    """Call once at process startup, before anything else touches
    action_events. A row still decision='pending' means the process
    restarted (or crashed) while an operator's answer was in flight — the
    in-memory Future control.py was awaiting is gone and will never resolve,
    so the row would otherwise sit looking like it's still awaiting an
    answer that's never coming. Returns the number of rows recovered."""
    try:
        with _lock, _conn() as c:
            cur = c.execute("""UPDATE action_events
                   SET decision = 'abandoned_restart', outcome = 'abandoned_restart'
                   WHERE decision = 'pending'""")
            c.commit()
            return cur.rowcount
    except Exception as exc:
        logger.warning("recover_abandoned_actions failed: %s", exc)
        return 0


# ── Plant status (status_heartbeat.py's persisted rollup) ─────────────────────


def upsert_plant_status(*, status_level: str, narrative: str) -> None:
    """status_level and narrative always move together — status_heartbeat.py
    only calls this when a real check (full diagnosis) just ran, never on a
    tick that skipped checking. Deliberately not split into a
    faster-moving "level" update and a slower "narrative" update: monitor.py
    only tracks numeric threshold excursions, not discrete equipment state
    (offline/running flags), so a level derived from it alone can say
    Normal while a full diagnosis's narrative says Fault Detected — an
    earlier version of this function had exactly that split and produced
    that mismatch. status_level here is always extracted from the same
    narrative it's stored with, so the two can never disagree."""
    try:
        with _lock, _conn() as c:
            now = datetime.now(timezone.utc).isoformat()
            c.execute(
                """INSERT INTO plant_status
                   (site_id, status_level, level_updated_at, narrative, narrative_updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(site_id) DO UPDATE SET
                     status_level = excluded.status_level,
                     level_updated_at = excluded.level_updated_at,
                     narrative = excluded.narrative,
                     narrative_updated_at = excluded.narrative_updated_at""",
                (_SITE_ID, status_level, now, narrative, now),
            )
            c.commit()
    except Exception as exc:
        logger.warning("plant_status write failed: %s", exc)


def get_plant_status() -> dict | None:
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT * FROM plant_status WHERE site_id = ?", (_SITE_ID,)
        ).fetchone()
        return dict(row) if row else None


# ── Read functions (used by audit page + audit-mcp) ───────────────────────────


def get_session_summaries(
    limit: int = 50,
    status_filter: str | None = None,
    hours_back: int | None = None,
) -> list[dict]:
    with _lock, _conn() as c:
        clauses, params = [], []
        if status_filter:
            clauses.append("status LIKE ?")
            params.append(f"%{status_filter}%")
        if hours_back is not None:
            cutoff = (
                datetime.now(timezone.utc) - timedelta(hours=hours_back)
            ).isoformat()
            clauses.append("ts >= ?")
            params.append(cutoff)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        rows = c.execute(
            f"SELECT * FROM session_summaries {where} ORDER BY id DESC LIMIT ?",  # nosec B608
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def get_session_summary(session_id: str) -> dict | None:
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT * FROM session_summaries WHERE session_id = ?", (session_id,)
        ).fetchone()
        return dict(row) if row else None


def get_summaries_by_equipment(equipment: str, hours_back: int = 24) -> list[dict]:
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours_back)).isoformat()
    with _lock, _conn() as c:
        rows = c.execute(
            """SELECT * FROM session_summaries
               WHERE equipment LIKE ? AND ts >= ?
               ORDER BY id DESC""",
            (f"%{equipment}%", cutoff),
        ).fetchall()
        return [dict(r) for r in rows]


def get_action_events(session_id: str | None = None, limit: int = 50) -> list[dict]:
    with _lock, _conn() as c:
        if session_id:
            rows = c.execute(
                """SELECT * FROM action_events
                   WHERE session_id = ? ORDER BY id DESC LIMIT ?""",
                (session_id, limit),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT * FROM action_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]


def get_history(start: str, end: str, equipment: str | None = None) -> list[dict]:
    """Return session summaries + their action events in causal order (for narrative)."""
    with _lock, _conn() as c:
        if equipment:
            summaries = c.execute(
                """SELECT * FROM session_summaries
                   WHERE ts BETWEEN ? AND ? AND equipment LIKE ?
                   ORDER BY ts ASC""",
                (start, end, f"%{equipment}%"),
            ).fetchall()
        else:
            summaries = c.execute(
                "SELECT * FROM session_summaries WHERE ts BETWEEN ? AND ? ORDER BY ts ASC",
                (start, end),
            ).fetchall()
        result = []
        for row in summaries:
            s = dict(row)
            actions = c.execute(
                "SELECT * FROM action_events WHERE session_id = ? ORDER BY ts ASC",
                (s["session_id"],),
            ).fetchall()
            s["actions"] = [dict(a) for a in actions]
            result.append(s)
        return result


_init_db()
