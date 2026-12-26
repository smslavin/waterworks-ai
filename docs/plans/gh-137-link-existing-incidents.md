# Plan: Link incidents to the units they name

Issue: #137 · Status: done · Accepted: 2026-12-26

## Intent
No unit has an incident history: 1,886 incidents here and 1,013 in Eastside are linked to nothing.
New incidents should reach their unit's history, the existing ones should be linked where that is
certain, and the Historian should use the result.

## What reading the code found
- **Each incident is a copy of an area's diagnosis.** `run_specialist()` records the last 500
  characters of a specialist's answer once per unit in its area, whatever the text says.
- **Most copies aren't about their unit.** 268 of the 560 diagnoses here name none of their area's
  units: "MQTT broker unavailable", or a treatment report about the intake screen. With every copy
  linked, only 27 of the 100 newest entries (10 units, 10 each) would name the unit they are under.
- **The Historian isn't told about the history.** It has `memory__get_equipment_history`, but its
  prompt says "Tools available: InfluxDB only".
- **A failed recording is invisible.** `call_mcp_tool()` returns text that starts with "Error"; it
  doesn't raise. The loop reads neither that nor an exception.
- **The database must not be upgraded by accident.** memory-mcp runs `ladybug` 0.20.4. Once 0.23.1
  has written to a graph file, 0.20.4 can't open it (tried on a copy).

## Decisions
1. **An incident belongs to the units its diagnosis names.** The same rule for new and existing
   ones. It compares the saved text with the names of the area's units, ignoring case.
2. **A new diagnosis that names no unit isn't recorded as an incident.** It is logged. The session
   stays in `metrics.db`, and a confident finding still goes to the specialist's memory.
3. **Existing incidents without a verdict stay unlinked**: "unable_to_determine", "out_of_scope",
   "normal_(all_areas)". A status that starts with `fault_detected` or `anomaly_detected` counts,
   whatever the older parser added to it. No status is edited.
4. **The repair is a script in the repo.** Both plants need it, and so does the demo VM. It shows
   what it would do; `--apply` does it.

What the repair does, tried on copies of both graphs:

| | Here | Eastside |
|---|---|---|
| Incidents | 1,886 | 1,013 |
| Linked | 446 | 344 |
| Left: no verdict | 201 | 39 |
| Left: a copy for a unit the text doesn't name | 1,239 | 630 |

Every unit gets a history, from 12 incidents (Clarifier_01) to 77 (RawWater_01) here, and from 2
(UV_02) to 63 (RawWater_01) in Eastside.

## Files that change
- `memory-mcp/pyproject.toml`, `memory-mcp/requirements.txt`, `memory-mcp/uv.lock`: core `>=1.12.0`,
  with `uv lock --upgrade-package fieldworks-core` so that `ladybug` stays at 0.20.4
- `memory-mcp/server.py`: the tool descriptions say "ID or name"
- `memory-mcp/link_incidents.py` (new): the repair
- `chat-ui/multi_agent_loop.py`: `_record_incidents()` replaces the loop in `run_specialist()`: named
  units only, and a failure is logged with the session and the unit. The Historian's prompt says when
  to call `memory__get_equipment_history`, and that an incident is a past diagnosis, not a reading.
- `tests/test_record_incidents.py`, `tests/test_link_incidents.py` (new)
- `README.md`, `docs/ARCHITECTURE.md`: which units an incident is recorded for; how to run the repair

## Other repos
fieldworks-core 1.12.0 must be on PyPI first (fieldworks-build/fieldworks-core#67).

## Order of work
1. Failing tests for the recording, then `_record_incidents()`.
2. Upgrade memory-mcp's core. Check that `ladybug` didn't move.
3. The Historian's prompt.
4. `link_incidents.py` with its tests, then a run on copies of both graphs.
5. With memory-mcp stopped, repair this plant's graph. Then the live diagnosis.
6. After the waterworks-ai release: update Eastside, and repair its graph.

How the repair works: it groups unlinked incidents that share a session, diagnosis, status and
confidence. The size of a group gives the area (2 Intake, 3 Distribution, 5 Treatment), read from the
graph's own unit counts. It links one copy to each unit of that area that the text names.

## Risks
- **A unit can be named without being at fault**: "RawWater_02 providing adequate supply". That
  incident appears in RawWater_02's history. The entry's text says so, and it does concern the unit.
- **A new incident can be missed** if a specialist writes "the clarifier" and not `Clarifier_01`.
  The log line shows how often.
- **The repair changes real data.** It refuses to run while memory-mcp is running, copies the
  database files first, and adds all links in one transaction. It never deletes or edits a node. A
  group with a link is skipped, so a second run adds nothing.
- **A group of another size**, or two areas with the same number of units: left alone and listed.

## Rejected alternatives
- Link every copy, as the issue first suggested: the unit is certain, but the text usually isn't
  about it. The ten newest entries are all that `get_equipment_history` returns.
- Delete the copies nobody needs: the issue rules it out, and unlinked ones do no harm.
- Ask a model which unit each diagnosis is about: costs money, and can't be checked.
- Repair on memory-mcp's startup: it would change data without anyone asking.

## Proof
- `tests/test_record_incidents.py`: named units only; none named records nothing and logs; an "Error"
  result and an exception are both logged with session and unit, and the diagnosis still finishes.
- `tests/test_link_incidents.py`, on a graph seeded from `topology.yaml`: the right links; the preview
  writes nothing; a second run adds nothing; no node changes; an unknown group size is listed; it
  refuses while memory-mcp's port answers.
- On copies of both graphs: the numbers in the table above.
- Live: a diagnosis of a simulated fault adds an incident to that unit's history. Asked "Has
  RawWater_01 had this problem before?", the Historian calls `memory__get_equipment_history` and
  gives dates from it.
- `scripts/verify.sh` ends with `VERIFY OK`.

## Changes during build
- **New incidents use the whole answer, not only the saved end** (decision 1). In 12 live runs the
  end named the faulty pump in 6, and the whole answer in all 12. The end is still what is saved.
  Existing incidents have only the end.
- **memory-mcp says which unit is unknown.** MCPServer hides the message of any exception but
  `ToolError`, so the log would have said only "Error executing tool record_incident".
- **The Historian's prompt needed more than a mention of the tool.** It used the history in 0 of 6
  runs of "Has RawWater_01 had this problem before?" and asked for details instead. It now knows it
  gets no reply, looks up a named unit's incidents, and always queries the last hour. Status comes
  from the newest trend data only: without that rule, a healthy pump was "Fault Detected" in 8 of 8.
- **The repair opens the database directly**, not with `GraphClient`, which has no read-only mode and
  no `close()`. It copies the database only if there is something to link.
- Whole names only, so one link fewer here: 445. Left because the unit isn't named: 1,240.
- The live check ran without InfluxDB (Docker was off): real models, simulator, aggregator and
  memory-mcp on a copy of the repaired graph, with made-up trend data.
- **A risk that stays:** in 1 of 8 diagnoses of a pump without a fault, Cascade said "Anomaly
  Detected" partly because of its history.
