# Plan: Record incidents only on the affected units

Issue: #141 · Status: done · Accepted: 2026-12-26

## Intent
A diagnosis should mark only the units it is about: in the incident history, in the specialists'
memory and on the plant graph. And every specialist should report on its own area, whatever the
question is about. v3.10.0 waits for this.

## What reading the code found
- **`_run_specialist()` sends the bare question.** Core 1.13.0 has `specialist_question()`, which
  adds this specialist's part. With it, the status was right in 150 of 150 runs (fieldworks-core#70).
- **Three places mark units that aren't affected:**
  - `_record_incidents()` uses every unit the answer names (#137).
  - `memory__append_specialist_memory` writes "Fault Detected on" and every unit in the area.
  - `applySpecialistFindings()` in the frontend colors every node in the area.
- **`_ensure_findings()` has its own copy of the block**, without the new line. That caused the one
  miss in 150.
- **Old memory doesn't undo the note.** Each specialist starts with its whole memory file, about
  140 KB here, full of findings on "every unit". With a copy of those files, the status was right in
  29 of 30 runs and the affected units in 27.

## Decisions
1. **Area specialists get `specialist_question()`.** The Historian keeps the bare question: it
   covers no area. The reactive path goes through the same function, so it gets the note too.
2. **`_affected_units()` turns the verdict's `units` into this plant's units.** It accepts a name or
   an ID in any case, and only units in the specialist's area. Anything else is logged and dropped.
3. **No affected units means no incident.** If the status isn't Normal and the list is empty or
   missing, log the session and the specialist, and record nothing.
4. **The memory entry names the affected units**, or says "units not given". It is still written,
   because it belongs to the specialist and not to a unit.
5. **The graph colors the affected units and sets the rest of the area to normal.** `specialist_done`
   gets `units`. If a finding isn't Normal and has no units, the whole area is colored as today: a
   display must not hide a problem because it can't place it.
6. **`_ensure_findings()` uses core's `FINDINGS_BLOCK`** and not its own copy.

## Files that change
- `chat-ui/multi_agent_loop.py`: decisions 1 to 4 and 6, and `units` in the event. `_units_named()`
  goes away.
- `chat-ui/requirements.txt`, `pyproject.toml`, `uv.lock`: core `>=1.13.0`, with only core upgraded
- `chat-ui/frontend/src/composables/useSSE.ts`, `stores/topology.ts`: decision 5
- `chat-ui/static/`: the frontend build
- `tests/test_record_incidents.py`, `tests/test_multi_agent_ensure_findings.py`, and the frontend's
  `useTopologyStore.test.ts`
- `memory-mcp/link_incidents.py`: one comment that names `_units_named()`
- `README.md`, `docs/ARCHITECTURE.md`: "the units it names" becomes "the affected units"

## Other repos
- fieldworks-core 1.13.0 must be on PyPI first.
- fieldworks-spec#38 describes the line. It doesn't block this.

## Order of work
1. Failing tests, committed and locked.
2. Upgrade core in chat-ui, then the backend.
3. The frontend, its build, and a look at the graph with `scripts/ui-check.mjs`.
4. A live run with real models, the simulator and memory-mcp on scratch data.
5. Docs. After the merge: the v3.10.0 release PR.

## Risks
- **A real fault goes unrecorded** when the model leaves the line out. The log says so, and the
  session, its status and the memory entry are still there.
- **A unit turns normal on the graph too early.** A finding on UV_01 sets UV_02 to normal even if an
  alarm had colored it. Today a Normal finding already does that to the whole area.
- **The chat text shows the new line.** It is one readable line in the findings block.

## Rejected alternatives
- Fall back to the units the text names: that is the rule this replaces. In 18 fault answers it
  picked 42 healthy units.
- Record on the whole area if the line is missing: the same problem, only less often.
- Clean up the old memory files here: they are operator data and need their own decision.

## Proof
- `tests/test_record_incidents.py`: only the affected unit; several; an ID or another case; a unit of
  another area is dropped and logged; an empty or missing list records nothing and logs; a Normal
  verdict records nothing. The memory entry names the affected units only.
- A test that each area specialist gets its note, and the Historian the bare question.
- `tests/test_multi_agent_ensure_findings.py`: the request for a missing block has the new line.
- Frontend tests: only the affected node is colored and the rest of the area is normal; without
  units, the whole area is colored.
- Live: with a fault on RawWater_01, a question about it adds one incident, on RawWater_01.
- `scripts/verify.sh --all` ends with `VERIFY OK`.

## Changes during build
- The live run used three cases, not one. With a run-status fault on RawWater_01, a question about
  it added one incident, on RawWater_01. With a lamp failure on UV_01, a question about UV_02 added
  one on each UV unit and none on the other three: UV_02 read `Running=0`, so the model counted it.
  A question about a healthy Intake area recorded nothing.
- The browser check was a throwaway Playwright script, not `scripts/ui-check.mjs`: it had to read the
  `specialist_done` event too.
