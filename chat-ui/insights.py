"""Saving an operator insight: the dispatch behind POST /api/insight.

Each insight category in topology.yaml names a target. A category that
requires review is queued in insight_reviews for an engineer; otherwise the
insight goes straight to its target: an Observation in the knowledge graph,
a line in the specialist's memory file, or the audit log.

Moved out of backend.py's route (gh-29), where a failed memory-mcp write
still answered {"status": "ok"}, and `specialist`/`session_id` were only
assigned inside one branch.
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from collections.abc import Awaitable, Callable
from contextlib import closing
from datetime import datetime, timezone

import audit

logger = logging.getLogger(__name__)


class SaveFailed(Exception):
    """The insight was not stored; the message says why."""


async def save(
    *,
    node_id: str,
    category: dict,
    note: str,
    specialist: str | None,
    call_tool: Callable[[str, dict], Awaitable[str]],
    db_path: str,
) -> dict:
    target = category["target"]
    label = category["label"]

    if category.get("requires_review", False):
        review_id = str(uuid.uuid4())
        try:
            # insight_reviews is created by audit-mcp at its startup.
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """INSERT INTO insight_reviews
                       (id, node_id, category_id, category_label, target, note, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        review_id,
                        node_id,
                        category["id"],
                        label,
                        target,
                        note or None,
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
        except sqlite3.Error as exc:
            raise SaveFailed(f"could not queue the review: {exc}") from exc
        _count_save(db_path, node_id, category, target)
        return {"status": "queued", "review_id": review_id}

    if target == "graph_observation":
        await _call(
            call_tool,
            "memory__record_observation",
            {
                "session_id": str(uuid.uuid4()),
                "equipment_id": node_id,
                "text": note or f"Operator insight: {label}",
                "confidence": 1.0,
                "specialist": specialist or "operator",
            },
        )
    elif target == "specialist_memory":
        await _call(
            call_tool,
            "memory__append_specialist_memory",
            {
                "specialist": specialist or node_id,
                "content": note or f"Operator insight ({label}) on {node_id}",
            },
        )
    else:
        audit.log(
            "insight_saved",
            node_id=node_id,
            category_id=category["id"],
            category_label=label,
            target=target,
            note=note or None,
        )
    _count_save(db_path, node_id, category, target)
    return {"status": "ok"}


async def _call(call_tool, name: str, args: dict) -> None:
    # call_mcp_tool reports every failure as text starting with "Error".
    result = await call_tool(name, args)
    if result.startswith("Error"):
        raise SaveFailed(result)


# One row per stored insight, so the topology badges can be read back after a
# reload (gh-100). The four targets can't answer "how many insights does this
# node have": specialist memory isn't keyed by node, the audit log is
# encrypted, and the graph mixes operator and AI observations. Created here,
# not by audit-mcp, so counting doesn't depend on audit-mcp having started.
_SAVES_DDL = """CREATE TABLE IF NOT EXISTS insight_saves (
    node_id TEXT NOT NULL, category_id TEXT NOT NULL,
    target TEXT NOT NULL, saved_at TEXT NOT NULL)"""


def _count_save(db_path: str, node_id: str, category: dict, target: str) -> None:
    """Record a save that has already reached its target.

    A failure here is logged, not raised: the insight is stored, and telling
    the operator it failed would be worse than an under-counted badge.
    """
    try:
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute(_SAVES_DDL)
            conn.execute(
                "INSERT INTO insight_saves (node_id, category_id, target, saved_at)"
                " VALUES (?, ?, ?, ?)",
                (
                    node_id,
                    category["id"],
                    target,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
    except sqlite3.Error as exc:
        logger.error("insight for %s saved but not counted: %s", node_id, exc)


class ReadFailed(Exception):
    """The review queue could not be read; the message says why."""


def list_pending(db_path: str) -> list[dict]:
    """Every unresolved insight review, newest first.

    Read straight from insight_reviews, the table save() queues into, so the
    mobile page (gh-6) doesn't depend on the aggregator or audit-mcp being
    up. Unlike audit__list_pending_reviews there is no age window: a review
    that has waited ten days is still waiting.
    """
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT id, node_id, category_id, category_label, target,
                          note, created_at
                   FROM insight_reviews
                   WHERE resolved_at IS NULL
                   ORDER BY created_at DESC"""
            ).fetchall()
    except sqlite3.Error as exc:
        raise ReadFailed(f"could not read the review queue: {exc}") from exc
    return [dict(r) for r in rows]


def node_counts(db_path: str) -> dict[str, int]:
    """Stored insights per node, for the topology badges (gh-100)."""
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            conn.execute(_SAVES_DDL)
            rows = conn.execute(
                "SELECT node_id, COUNT(*) FROM insight_saves GROUP BY node_id"
            ).fetchall()
    except sqlite3.Error as exc:
        raise ReadFailed(f"could not read insight counts: {exc}") from exc
    return dict(rows)
