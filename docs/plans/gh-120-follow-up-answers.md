# Plan: Answer follow-ups without a re-diagnosis (fieldworks-core 1.9.0)

Issue: #120 · Status: done · Accepted: 2026-12-25

## Intent
Send core 1.9.0's `FOLLOW_UP_INSTRUCTION` on follow-up turns: a follow-up answers the
question, and carries a verdict block when the status changed or a new diagnosis was asked
for. Record an honest status for those turns.

## What reading the code found
- **The single-agent prompt suppresses changed statuses.** `claude_loop.py` ends its output
  section with "Omit both blocks for general conversation or follow-up questions that do not
  constitute a fresh equipment diagnosis or a status overview." That is the likely reason the
  model skipped the block in 7 of 8 runs where the status had changed
  (fieldworks-core#51's check).
- **Two paths record a status nobody gave.** `_run_cascade_only()` writes "Normal" for every
  follow-up. Single-agent mode falls back to `extract_status_single()`'s keyword guess, so
  "no sign of a fault" can be recorded as "Fault Detected".
- **"Unknown" would flood the incident list.** audit-mcp's `list_incidents` returns every
  session whose status isn't like "Normal". That includes "Unknown", which today means a
  diagnosis that failed and belongs there. This answers the issue's open question.
- **The enterprise panel has follow-ups too.** The issue names single and multi mode only.

## Decisions
- **A follow-up with no block is recorded with status NULL and confidence NULL**: no verdict
  was given on this turn. SQL's `NULL NOT LIKE` leaves it out of `list_incidents` with no
  audit-mcp change, and "Unknown" keeps meaning a failed diagnosis. The other audit tools
  still return the session, with `status: null`.
- **A follow-up with a block** is recorded with that block's status and confidence.
- **First turns don't change**, including the keyword fallback.

## Files that change
- `chat-ui/verdict.py`: re-export `FOLLOW_UP_INSTRUCTION`; add `is_follow_up(messages)` (an
  assistant message before the last one), used by all three loops.
- `chat-ui/claude_loop.py`: on a follow-up, a second system block after the cached one; the
  "Omit both blocks" sentence covers general conversation only; the summary rule above.
- `chat-ui/multi_agent_loop.py`: `_cascade_rounds()` takes a `follow_up` flag that adds the
  block after `cache_system(...)`. Only `_run_cascade_only()` sets it. It records the parsed
  verdict instead of "Normal".
- `enterprise/orchestrator/enterprise_loop.py`: append the instruction on follow-ups.
- `chat-ui/session_store.py`: `status: str | None`; a helper that applies the rule, so both
  modes share it.
- Core pins to `>=1.9.0` in `chat-ui` and the three enterprise services (`requirements.txt`,
  `pyproject.toml`, `uv.lock`), keeping the enterprise layer on one version as in #117.
- Tests, and `CLAUDE.md`'s FINDINGS section (one line).

## Order of work
0. Needs fieldworks-core 1.9.0 on PyPI.
1. Pins and locks, venvs synced; the suite passes on 1.9.0.
2. Failing tests, then `is_follow_up()` and the three loops.
3. Session status, with tests.
4. Live check, `scripts/verify.sh`, review against `REVIEW.md`.

## Risks
- **A dispatched specialist gets the instruction and skips FINDINGS.** Specialists build their
  own system prompt. A test checks that fan-out never sends the instruction.
- **Prompt caching breaks.** The cached block stays first and unchanged; a test compares it on
  first and follow-up turns. Editing the "Omit" sentence costs one cache miss after upgrading.
- **A reader expects a status string.** The column is already nullable. Only
  audit-mcp's `list_incidents` filters on it in use, and that query handles NULL
  (`session_store.get_session_summaries` can filter too, but nothing calls it).
- **Old rows.** The local `metrics.db` has no `multi-followup` rows, so nothing needs correcting.

## Rejected alternatives
- **Record "Unknown"**, as the issue suggests: every harmless follow-up becomes an incident.
- **Carry the last reported status forward**: true for display, but the record would claim a
  finding this turn didn't make, and one fault would be listed once per question.
- **Send the instruction to Ollama models**: `openai_loop.py` sends no system prompt and writes
  no session summary.

## Proof
- Tests: in all three loops a follow-up carries the instruction and a first turn doesn't;
  fan-out specialists never do; the cached block is identical on both.
- Tests: a follow-up with a Fault block records "Fault Detected"; one without records NULL,
  even when its text says "no fault", and doesn't appear in `list_incidents`; a failed
  diagnosis ("Unknown") still does.
- Live, about 30 short model calls with simulated readings: unchanged, recovered, worse, "run a
  new diagnosis" and a general question, 3 runs each for the single-agent and Cascade prompts.
- Live on the running stack: diagnose RawWater_01, ask "is flow still dropping?", inject
  suction starvation, ask again. The second answer updates the status. Then clear the fault.
- `scripts/verify.sh` ends with `VERIFY OK`.

## Changes during build
- **Cascade gets a guard after core's instruction** (`_CASCADE_FOLLOW_UP` in `multi_agent_loop.py`). Its follow-up tools are `control__*` and `audit__*` only, so it can't see current values. In the first live run, during a real fault, it answered from an old audit record that flow wasn't dropping and lowered the status from Fault to Anomaly. It now says it can't check, points to a new diagnosis, and writes no block. So in multi-agent mode a follow-up never changes the status; giving those turns live readings is a separate change.
- Model check with simulated readings (before the guard): 30 of 30 right, 3 runs per case, single-agent and Cascade prompts.
- Live stack, single-agent: diagnosis Anomaly Detected, then 45 s into suction starvation "is flow still dropping?" gave Fault Detected, recorded as such.
- Live stack, multi-agent, with the guard: 5 follow-ups during the fault, none with a block, all recorded with status NULL.
- In the first live run a single-agent follow-up with nothing changed still wrote a block, with the same status. Harmless: the status shown stays right.
- `list_incidents` is tested by running its filter against the summary table, not by importing audit-mcp.
