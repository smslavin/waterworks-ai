# Plan: Use core's trust layer and honor the trust mode

Issue: #148 · Status: done · Accepted: 2026-12-29

## Intent
chat-ui should do what `facility.trust_mode` says, through `fieldworks.trust`. Today every mode runs as
SUPERVISED, so a facility that sets ADVISORY gets a system that can still write after an approval.

## What reading the code found
- **Core covers the decision, not the grant.** It has the modes, the dispatch, the waiting list for
  approvals and the result texts. The one-time grant for the exact arguments (#12) is only here.
- **Core's texts for approved and denied are identical to ours**, so SUPERVISED reads the same.
- **Core's `ActionEventStore` can't replace our table.** It has no `action_id` and adds a row per step.
  Ours updates one row from proposal to outcome, and `recover_abandoned_actions()` needs that.
- **A decorator is on the wrong function.** `@asynccontextmanager` belongs to `lifespan()` but sits on
  `_log_trust_mode()`. Both work by accident, with a deprecation warning from Starlette.

## Decisions
1. **This release honors SUPERVISED and ADVISORY.**
2. **COLLABORATIVE and AUTONOMOUS run as SUPERVISED**, which asks for more approval and never less.
   chat-ui says so in the header of the desktop and mobile pages, and in the log and the startup record
   as today.
3. **`ToolCall._propose()` asks core's `resolve_disposition()`** what to do. An auto-approval can't
   come up with these two modes; if it does, the call fails and nothing is written.
4. **In ADVISORY no write is possible**, for three separate reasons: models aren't offered the two
   execution tools, no grant can be made, and `_execute_if_granted()` refuses. The prompt tells Cascade
   to propose and then leave the action to the operator.
5. **A recommendation doesn't wait.** It gets its row at once: `recommended`, `trust-mode:advisory`,
   `trust_mode`, outcome `not_executed`. A new `action_recommended` event shows it as a card with the
   reason and no approve button, on the desktop, on mobile and for reactive alarms.
6. **Core's `PendingActionRegistry` and `format_decision_result()` replace our copies.** The grants stay
   in `control.py`.
7. **The `action_events` table stays**, and core's `check_approver()` checks each decision.
8. **The decorator moves back to `lifespan()`.**

## Files that change
- `chat-ui/trust.py` (new): the configured mode, the mode in force, and whether they differ
- `chat-ui/tool_dispatch.py`, `chat-ui/control.py`, `chat-ui/session_store.py`
- `chat-ui/claude_loop.py`, `chat-ui/multi_agent_loop.py`, `chat-ui/reactive_loop.py`: tools offered,
  prompt text, and the new event
- `chat-ui/backend.py`: startup record, `/api/site`, the decorator
- `chat-ui/frontend/src/`: the mode in the header, the card. `chat-ui/static/`: the build
- `chat-ui/mobile/app.js` and its page
- `tests/test_trust_mode.py` (new), `tests/test_approval_flow.py`, `tests/test_operator_identity.py`,
  frontend tests
- `CLAUDE.md` (it has about 14 KB, the most a test allows), `README.md`, `docs/ARCHITECTURE.md`,
  `topology.yaml` comment

## Other repos
- fieldworks-spec: the next release changes the note. SUPERVISED and ADVISORY are honored, the other
  two are still a gap. The issue's outcome allows this, because the operator is told.
- waterworks-ai: a new issue for COLLABORATIVE and AUTONOMOUS, drafted when this is built.

## Order of work
1. Core's registry and texts, with every existing approval test unchanged and passing.
2. The mode and ADVISORY in the backend, tested through all three loops.
3. The desktop and mobile pages, checked with `scripts/ui-check.mjs`.
4. A live run in each mode against the simulator, on scratch data.
5. Docs.

## Risks
- **SUPERVISED changes by accident.** Step 1 may not edit the existing tests in
  `test_approval_flow.py` and `test_control_gate.py`.
- **A write gets through in ADVISORY.** Each of the three guards has its own test, with the other two
  turned off.
- **The operator misses a recommendation.** It is stored like any action, so the audit tools find it.
- **The operator's own controls still work in ADVISORY**, such as the demo's fault buttons. The mode
  limits the agents, not people.

## Rejected alternatives
- All four modes now: two of them write without a person. That needs a range check, limits checked
  before the write, and a way to tell the operator, in a demo that people copy.
- Refuse to start on a mode we don't honor: the plant would lose its monitoring over a setting whose
  fallback is stricter.
- Move the records to core's store: it splits the audit trail over two formats and loses the link from
  proposal to outcome.

## Proof
- The existing approval and grant tests pass unchanged.
- In ADVISORY, through all three loops: no call reaches the simulator, the turn doesn't wait, and the
  row names the mode and no person.
- With COLLABORATIVE or AUTONOMOUS set, a write still needs approval and both pages say which mode is
  in force.
- chat-ui starts without Starlette's lifespan warning.
- `scripts/verify.sh --all` ends with `VERIFY OK`

## Changes during build
- **Core's `PendingActionRegistry` isn't used** (decision 6). It registers only inside a running event
  loop, and the grant tests, which had to stay as they are, register outside one. It also keeps an entry
  after a client disconnects. `control.py` keeps the waiting list; core supplies the modes, the
  dispatch, the approver record and the texts.
- **`session_store.py` and `tests/test_approval_flow.py` didn't change.**
- **`push.py` and `recent_alerts.py` did.** A recommendation has its own notification title, and the
  mobile page lists recent ones.
- **The mode in the header is its own component**, `TrustChip.vue`.
- **ADVISORY recommends less while the fault still shows.** In live multi-agent runs asked to clear a
  fault, it recommended the clear in 1 of 9 with faulty readings (SUPERVISED: 7 of 9) and in 4 of 5
  with recovered ones (5 of 5). Otherwise it told the operator to restore the readings first. A
  stronger prompt made no clear difference (5 runs each way), so it was left out.
- **The pages were checked with a separate browser script**, not `scripts/ui-check.mjs`, because the
  check needed plants set to `advisory` and `collaborative`.
