"""The FINDINGS and SUMMARY blocks: annotate() wraps a chat stream with them.

The templates and the one parser are fieldworks-core's
(`fieldworks.agents.verdict`, spec Part III "Verdict Blocks"); core's
specialist and orchestrator prompts already embed them. What stays here is
host behavior: annotate() wraps a chat event stream and emits
{"type": "verdict", ...} as soon as a block is complete. The panels,
session_store and diagnose_plant_mcp read that event instead of the text
(gh-25: five hand-written parsers had drifted apart).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fieldworks.agents.verdict import (  # noqa: F401 — re-exported
    FINDINGS_BLOCK,
    FINDINGS_INSTRUCTION,
    FOLLOW_UP_INSTRUCTION,
    STATUSES,
    SUMMARY_BLOCK,
    SUMMARY_INSTRUCTION,
    parse,
)

# Stream events from a loop to annotate(), never forwarded. Between them a
# verdict in the text is not reported: the turn has no live reading behind it.
HOLD = "verdict_hold"
RELEASE = "verdict_release"


def is_follow_up(messages: list[dict]) -> bool:
    """Whether the last message continues a conversation the agent has already
    answered in. Such a turn gets FOLLOW_UP_INSTRUCTION, and may carry no
    verdict (spec Part III, Follow-up turns; gh-120)."""
    return any(m["role"] == "assistant" for m in messages[:-1])


def _event(verdict: dict) -> str:
    return json.dumps({"type": "verdict", **verdict})


def _supersedes(final: dict, sent: dict | None) -> bool:
    """Whether the final parse should go out: nothing was sent yet, or it is
    the block already sent, now complete."""
    if sent is None:
        return True
    return final != sent and final["block"].startswith(sent["block"])


async def annotate(chunks: AsyncIterator[str]) -> AsyncIterator[str]:
    """Pass a chat event stream through, adding one verdict event.

    Text is joined the way the frontend joins it (useSSE.ts: a blank line
    after a tool call), so the verdict's "block" is a substring of what the
    panel holds. The verdict goes out as soon as a block is complete, which
    lets a leading SUMMARY show while the detailed breakdown still streams,
    and at the latest just before "done".

    A verdict sent mid-stream can be cut short: fieldworks-core's parser may
    call a FINDINGS block complete before its observations arrive
    (fieldworks-core#52). So at "done" the final parse is sent again when it
    is a fuller version of the same block (gh-112). A different, later block
    never replaces the first. Readers keep the latest verdict event.

    After a HOLD event no verdict goes out until RELEASE (gh-125).
    """
    text = ""
    held = False
    after_tool_call = False
    sent: dict | None = None
    async for chunk in chunks:
        try:
            event = json.loads(chunk)
        except (TypeError, ValueError):
            yield chunk
            continue
        kind = event.get("type") if isinstance(event, dict) else None
        if kind in (HOLD, RELEASE):
            held = kind == HOLD
            continue
        if kind == "done" and not held:
            verdict = parse(text, final=True)
            if verdict is not None and _supersedes(verdict, sent):
                sent = verdict
                yield _event(verdict)
        yield chunk
        if kind == "tool_call":
            after_tool_call = True
        elif kind == "text":
            text += ("\n\n" if after_tool_call else "") + event.get("text", "")
            after_tool_call = False
            if sent is None and not held:
                verdict = parse(text, final=False)
                if verdict is not None:
                    sent = verdict
                    yield _event(verdict)
