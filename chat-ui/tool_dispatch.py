"""One model tool call, dispatched: the approval intercept, gated control
writes, and plain MCP calls, with their audit records and UI events.

Every chat loop must use this, openai_loop.py included: it called tools
itself until v3.11.0, so a local model could write with no approval.

Single-agent mode and both Cascade paths in multi-agent mode used to carry
their own copy of this (gh-24). The copies had already drifted: the denial
message read differently by mode, and single-agent wrote no audit record of
what an executed control write returned (fixed in gh-13 before this module
existed). The approval path moves an actuator and writes the compliance
record, so it lives in one place.

    call = ToolCall(name, args, session_id=..., call_tool=call_mcp_tool,
                    action_timeout=_ACTION_TIMEOUT)
    async for event in call.events():
        yield json.dumps(event)
    tool_results.append({..., "content": call.for_history()})
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

import audit
import auth
import control
import session_store
import trust
from fieldworks.trust import (
    Disposition,
    ProposedAction,
    dispatch_approver,
    format_decision_result,
    resolve_disposition,
)

PROPOSE_ACTION = "control__propose_action"

# Tool results are capped at this length in conversation history, so one
# large InfluxDB payload can't crowd out the context window. The UI event
# and the audit record keep the full text.
TOOL_RESULT_MAX_CHARS = 8_000


class ToolCall:
    """One tool_use block. Iterate events() to run it; afterwards `result`
    holds what goes back to the model and `is_error` whether it failed."""

    def __init__(
        self,
        name: str,
        args: dict,
        *,
        session_id: str,
        call_tool: Callable[[str, dict], Awaitable[str]],
        action_timeout: float,
        audit_fields: dict | None = None,
    ):
        self.name = name
        self.args = dict(args)
        self.session_id = session_id
        self._call_tool = call_tool
        self._timeout = action_timeout
        self._audit_fields = audit_fields or {}
        # Set on a granted control write: spec Part III wants operator_id on
        # write executions, not just on the approval.
        self._executed_by: dict[str, str] = {}
        self.result = ""
        self.is_error = False

    def _audit(self, event: str, **fields) -> None:
        audit.log(event, session_id=self.session_id, **fields, **self._audit_fields)

    async def events(self) -> AsyncIterator[dict]:
        self._audit("tool_call", tool=self.name, args=self.args)
        yield {"type": "tool_call", "tool": self.name, "args": self.args}

        if self.name == PROPOSE_ACTION:
            async for event in self._propose():
                yield event
        elif self.name in control.EXECUTION_TOOLS:
            await self._execute_if_granted()
        else:
            self.result = await self._call_tool(self.name, self.args)
            self.is_error = self.result.startswith("Error")

        self._audit(
            "tool_result", tool=self.name, result=self.result, **self._executed_by
        )
        yield {"type": "tool_result", "tool": self.name, "result": self.result}

    def for_history(self) -> str:
        if len(self.result) <= TOOL_RESULT_MAX_CHARS:
            return self.result
        return self.result[:TOOL_RESULT_MAX_CHARS] + "\n[truncated]"

    async def _propose(self) -> AsyncIterator[dict]:
        """Do what the trust mode says with a proposed action.

        SUPERVISED: hold the turn until the operator answers. Approval stamps
        a one-time grant for exactly this payload (control.resolve); it
        executes nothing by itself. ADVISORY: record and show it as a
        recommendation, and go on."""
        args = self.args
        disposition = resolve_disposition(trust.MODE)
        if disposition == Disposition.AUTO_APPROVE:
            # trust.py runs no mode that does this. A write without a person
            # must not start here by accident.
            raise RuntimeError(f"{trust.MODE.value} is not supported")
        proposal = {
            "action_type": args.get("action_type", ""),
            "target": args.get("target", ""),
            "attribute": args.get("attribute", ""),
            "value": args.get("value", ""),
        }
        action_id = str(uuid.uuid4())
        action = ProposedAction.from_tool_input(args, action_id)
        shown = {
            "action_id": action_id,
            "description": args.get("description", ""),
            **proposal,
        }
        if disposition == Disposition.RECOMMEND_ONLY:
            self._record_proposal(action)
            decided = dispatch_approver(trust.MODE, disposition)
            session_store.log_action_decision(action_id=action_id, **decided)
            self._audit("action_decision", action_id=action_id, **decided)
            yield {"type": "action_recommended", **shown}
            self.result = format_decision_result(action, decided["decision"])
            return

        yield {"type": "action_proposed", **shown}
        fut = control.register(action_id, {"session_id": self.session_id, **proposal})
        # Recorded before waiting: a restart or a dropped client while the
        # operator decides must not leave the proposal with no row at all.
        self._record_proposal(action)
        try:
            decision = await asyncio.wait_for(fut, timeout=self._timeout)
        except asyncio.TimeoutError:
            decision = "timed_out"

        # A timeout has no decider; anything else came through the approval
        # endpoint, so record who that can prove (gh-82).
        who = auth.approver() if decision != "timed_out" else {}
        session_store.log_action_decision(action_id=action_id, decision=decision, **who)
        self._audit("action_decision", action_id=action_id, decision=decision, **who)
        yield {"type": "action_decision", "action_id": action_id, "decision": decision}

        self.result = format_decision_result(action, decision)

    def _record_proposal(self, action: ProposedAction) -> None:
        session_store.log_action_proposed(
            action_id=action.action_id,
            session_id=self.session_id,
            action_type=action.action_type,
            target=action.target,
            value=action.value,
            description=action.description,
        )

    async def _execute_if_granted(self) -> None:
        """Run a control write only against a grant for exactly these args,
        and never in ADVISORY."""
        if trust.advisory():
            self.result = (
                "Refused: this plant runs in ADVISORY trust mode, so agents "
                "can't change anything. Use propose_action to recommend it to "
                "the operator, who makes the change."
            )
            self._audit("unapproved_execution_blocked", tool=self.name, args=self.args)
            return
        action_id = control.consume_grant(self.session_id, self.name, self.args)
        if action_id is None:
            self.result = (
                "Refused: no matching operator approval for this exact action. "
                "Call propose_action again and use the exact same "
                "target/attribute/value to execute."
            )
            self._audit("unapproved_execution_blocked", tool=self.name, args=self.args)
            return
        self._executed_by = {"action_id": action_id, **auth.approver()}
        self.result = await self._call_tool(self.name, self.args)
        self.is_error = self.result.startswith("Error")
        session_store.log_action_outcome(
            action_id=action_id,
            outcome=f"failed: {self.result[:200]}" if self.is_error else "ok",
        )
