# Plan: Give multi-agent follow-ups live readings

Issue: #125 · Status: done · Accepted: 2026-12-25

## Intent
A multi-agent follow-up such as "is flow still dropping?" is answered from values read on
that turn, and updates the status when they change it. Today Cascade can't read the plant,
so #120's guard makes it decline and leave the status alone.

## What reading the code found
- **`mqtt__read_tag` can return an old value that looks current.** It returns the first
  message it receives, which is the broker's retained one. Its timestamp is the time of
  receipt, and it has no retained flag. With the simulator stopped, that is the last value
  ever published, stamped "now".
- **`mqtt__scan` shows the difference.** Each entry has `retain`. The simulator publishes
  every 2 s and a scan watches for 5 s, so a live topic ends on `retain: false`. An entry
  still at `retain: true` was not published during the scan.
- **A full scan fits in history.** 33 process topics at about 135 characters each is roughly
  4,500, under the 8,000 cap. This is an estimate from the adapter's output format.
- **`influxdb__query_series` would mislead.** It returns raw points, oldest first, at one
  every 2 s. The 8,000 cap would cut off the newest ones.
- **Follow-ups already wait for a scan they don't use.** `run_multi_agent()` awaits
  `_fetch_process_state()` (a 5 s scan, cached for 60 s) before checking for a follow-up.
  Only specialist prompts use the result.
- **Tools are part of the cached prefix, ahead of the system prompt.** Extra tools on
  follow-ups mean a separate cache entry (see Risks).

## Decisions (the issue's open questions)
- **Cascade reads the values itself**, with two read-only tools on follow-up turns only:
  `mqtt__scan` and `influxdb__query`. Synthesis after a fan-out keeps `control__*` and
  `audit__*`. Both are matched by full name, so no other mqtt or influxdb tool gets in.
- **Scope:** Cascade narrows `topic_pattern` for one unit (`Plant/WTP/Pump/RawWater_01/#`)
  and scans everything for several areas or the whole plant. One call covers any question.
- **History: yes.** "Still dropping" is a trend. The prompt gives one query to adapt: the
  unit's last 30 minutes in 2-minute means.
- **"Run a new diagnosis" as a follow-up** is answered by Cascade from those readings, with a
  block, as single-agent mode does. The panel's "Diagnose again" still runs all four
  specialists.
- **No live reading, no status change, enforced in code.** #120's live run showed a wrong
  status reaching the screen during a real fault, so this doesn't rest on the prompt alone.

## Files that change
- `chat-ui/multi_agent_loop.py`
  - `_FOLLOW_UP_READ_TOOLS`, added to Cascade's tools when `follow_up` is set.
  - `_CASCADE_FOLLOW_UP`: replace "No live readings on this turn" with how to read. Scan
    before saying anything about current conditions; treat `retain: true` as not live; use the
    history query for trends; audit records are past sessions; if nothing live came back, say
    so and write no block; use no reading tools when the question doesn't need them.
  - `_LiveReads`: wraps the `call_tool` passed to `ToolCall`. It notes whether a scan returned
    at least one `retain: false` process reading, and after 4 reading calls returns an error
    telling Cascade to answer with what it has. Control and audit calls pass straight through,
    so the cap can't interrupt an approval.
  - `_run_cascade_only()`: emits `verdict_hold` at the start and `verdict_release` after the
    first live scan. If still held at the end, records status and confidence as NULL. Records
    the equipment named in the tool calls (`session_store.extract_equipment`) instead of `[]`.
  - Move `_fetch_process_state()` below the follow-up branch.
- `chat-ui/verdict.py`: `annotate()` consumes those two events without forwarding them, and
  sends no verdict event while held.
- `tests/test_follow_up_readings.py` (new), `tests/test_follow_ups.py`: below.
- `CLAUDE.md` (specialist table, follow-up line; it is at 13.8 KB of a 14 KB cap, so trim to
  fit), `docs/ARCHITECTURE.md` (step 5), `README.md` (multi-agent section).

## Order of work
1. Failing tests for the tool list, hold and release, the read cap and the session record.
2. `_LiveReads`, the tool list and the moved fetch.
3. `annotate()` and the session record.
4. The prompt, then a model check with simulated readings.
5. Live check, docs, `scripts/verify.sh`, review against `REVIEW.md`.

## Risks
- **Follow-ups stop sharing Cascade's cache entry.** Its prefix is 3,791 tokens. The first
  follow-up in each cache lifetime writes its own, slightly larger entry; later ones read it.
  So a question that needs no readings costs a little more than today, which departs from the
  issue's "no more than it does today". The system block itself is unchanged.
- **Slower answers.** A scan takes 5 s and adds a model round. Multi-agent follow-ups took
  7–11 s in #120's live check, against 16–24 s for single-agent ones that read values. Moving
  the unused fetch gives back up to 5 s.
- **Cascade scans when it needn't.** The model check includes general questions.
- **A plant that publishes less often than every 5 s** would look not live, and Cascade would
  decline. That is the safe direction, and it doesn't apply to this simulator.
- **A block written while held** shows as plain text in the answer, without changing the
  status. The prompt makes this unlikely.
- **A live scan of the wrong unit releases the hold.** The code checks that something live was
  read, not that it was relevant.
- **Cascade now has readings and control tools in one turn**, as single-agent mode does.
  Proposals still need approval and an exact grant.

## Rejected alternatives
- **Run the specialist that covers the equipment:** another model call and a routing step, a
  poor fit for questions across areas, and its findings would still need Cascade.
- **Have the backend scan first and put the values in the prompt:** every follow-up pays for
  it, and CLAUDE.md says the AI must find faults through tool calls.
- **Offer the reading tools on every Cascade turn**, to keep one cache entry: synthesis could
  then re-read what the specialists just read.
- **Offer `mqtt__read_tag` as well:** see the first finding. Specialists and single-agent mode
  already use it; that needs its own issue, probably in fieldworks-adapters.
- **Prompt rule only, no hold:** cheaper, but a wrong status during a fault is the failure
  this issue came from.

## Out of scope
- Writing follow-up findings to specialist memory or as LadybugDB incidents.
- The enterprise orchestrator, whose tools already return plant status.

## Other repos
None for this change. Possible fieldworks-adapters issue: `read_tag` should report `retain`.

## Proof
- Tests: a follow-up offers exactly `control__*`, `audit__*`, `mqtt__scan` and
  `influxdb__query`; synthesis offers neither reading tool; specialists never get the
  follow-up instruction.
- Tests: a verdict after a live scan reaches the panel and the session record. After a failed
  scan, an all-retained scan, or no scan, it reaches neither, and the record is NULL.
- Tests: the fifth reading call is refused without reaching the aggregator, and a proposal
  after it still completes. Existing approval tests pass on all three paths.
- Tests: the cached system block is the same on both kinds of turn; a follow-up doesn't call
  `_fetch_process_state()`.
- Model check, simulated readings, 3 runs each: unchanged, worse, recovered, whole plant, "run
  a new diagnosis", all retained, scan error, general question. The last one makes no reading
  calls.
- Live: diagnose RawWater_01, inject suction starvation, ask "is flow still dropping?" and see
  the status change; clear the fault, ask again and see it recover. Then stop the simulator
  and ask once more: it says it has no live values and the status stands.
- `scripts/verify.sh` ends with `VERIFY OK`.

## Changes during build
- **The first live run read the plant correctly but left the status alone.** With flow at 0 on a
  running pump, Cascade called one scan too little to act on. It had no normal ranges to judge
  against (only specialists' prompts carry them), and called its previous answer wrong because it
  no longer saw those readings. The prompt now includes ranges and fault modes from topology.yaml,
  says one live scan is enough, and says earlier readings were real. The simulated check had
  missed this by stating the range in its earlier diagnosis; that exchange is now one of its cases.
- **The follow-up block is cached as well.** With the reference it is long, and it never changes.
  A follow-up that reads nothing now reads 6,145 cached tokens, against 3,791 before.
- History averages are 3 minutes, not 2: four attributes would have come close to the 8,000 cap.
- New tests are in `tests/test_follow_up_readings.py`. `test_approval_flow.py` needed no change.
- The general-question case became two ("what does suction starvation mean?", "what usually causes
  a pump to cavitate?"). "What does suction pressure tell you?" can mean the current reading, and
  Cascade scanned for it.
- Model check: 33 of 33 (11 cases, 3 runs each), before the block was cached.
- Live, on scratch copies of the databases: Anomaly, then Fault Detected 45 s into suction
  starvation, then Normal after clearing it. A whole-plant scan was 5,495 characters. With the
  simulator stopped, every value came back retained but stamped with the current time; Cascade
  declined, and the session recorded NULL. Follow-ups that read took 8 to 17 s.
