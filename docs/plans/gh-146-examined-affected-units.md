# Plan: Record which units a session examined and which were affected

Issue: #146 · Status: done · Accepted: 2026-12-29

## Intent
A session summary should say which units the session read and which it found a problem on, as spec v0.9
defines. An auditor can then find every session that affected a unit.

## What reading the code found
- **`equipment` comes from call arguments only**, so a scan of the whole plant names no unit. It also
  counts units that were only named, for example in an audit query.
- **The search matches part of a name.** `LIKE '%Chlorine_01%'` would also match `Chlorine_010`.
- **IDs and names differ**: `raw_water_pump_1` is `RawWater_01`. Existing rows hold names.
- **The affected units are already known** in multi-agent mode (`_affected_units()`). Single-agent and
  follow-up turns parse the block but drop its units.

## Decisions
1. **New rows store IDs, as the spec asks.** Old rows keep their names and aren't rewritten.
2. **A search accepts an ID or a name**, in any case, and matches whole entries. audit-mcp looks up the
   other form in `topology.yaml`, so one search finds old and new rows.
3. **audit-mcp answers with names**, so old and new rows read alike and match what operators use. An
   entry the topology doesn't know is returned as stored.
4. **A unit is examined when a reading call returned something about it.** Reading calls are the MQTT
   and OPC-UA reads and scans, InfluxDB queries, `run_correlation` and `get_equipment_history`. Units
   come from the tag IDs in the result, and from names or IDs in the call or the result. Failed and
   empty results don't count, and neither does a topic tree, which holds no values.
5. **chat-ui's own snapshot doesn't count.** Single-agent mode puts the plant's current state in every
   prompt. Counting that would list the whole plant in every session.
6. **`affected_units` holds the units of every FINDINGS block that isn't Normal**, each once: the
   specialists', Cascade's own, or the single agent's. A follow-up verdict that is held back for lack
   of a live reading adds none. With no usable unit the column is NULL. `equipment` always includes
   these units.
7. **The affected-unit search is an option**, `affected_only`, on `query_by_equipment` and
   `query_history`. The answer also counts the sessions that examined the unit but have no
   `affected_units`, and says that this doesn't mean the unit was healthy.

## Files that change
- `chat-ui/session_store.py`: the column, ID lookup, and what counts as examined
- `chat-ui/claude_loop.py`, `chat-ui/multi_agent_loop.py`: pass results and affected units along
- `chat-ui/tool_dispatch.py`: only if the loops can't read `ToolCall.result` themselves
- `audit-mcp/server.py`: decisions 2, 3 and 7, and the field in every session answer
- `tests/test_examined_units.py`, `tests/test_audit_equipment_search.py` (new)
- `tests/test_session_store_topology.py`
- `README.md`, `docs/ARCHITECTURE.md`

## Other repos
- fieldworks-spec: the next release can drop this gap from its compatibility note.
- The enterprise history server needs no change: it passes each plant's rows through, new field
  included. It doesn't get `affected_only` now, because an older plant would refuse the argument.

## Order of work
1. The column and the ID lookup, with a test on a copy of an old database.
2. What counts as examined, tested on real result shapes from each tool.
3. The affected units, in all three session types.
4. audit-mcp's search and answers.
5. A live run with real models, the simulator and scratch data. Docs.

## Risks
- **An auditor reads a missing value as healthy.** The answer states the count of such sessions and
  what it means.
- **`equipment` gets long.** A plant-wide scan lists every unit. That is what the spec defines, and the
  new option is the narrow search.
- **audit-mcp can't read the topology.** It logs a warning, matches the text as given and returns what
  is stored.

## Rejected alternatives
- Store names and change the spec: a name can be changed for display, and v0.9 has just been released.
- A new audit-mcp tool: it would repeat `query_by_equipment` but for one condition, and give models one
  more similar tool to choose from.
- Fill in old rows from the audit log: the issue rules out rewriting them.

## Proof
- A scan of the whole plant lists every unit it returned. A failed or empty call lists none.
- Two specialists with findings on different units give both IDs, once each. A Normal finding gives
  none, and a finding without the line gives NULL.
- Searching by ID and by name gives the same old and new sessions. `Chlorine_01` doesn't match
  `Chlorine_010`.
- An old database opens, gets the column, and its rows are unchanged.
- `scripts/verify.sh` ends with `VERIFY OK`

## Changes during build
- **`chat-ui/session_units.py` is new.** The plan put this in `session_store.py`, but both loops update
  it as results come in, so it has its own class. `tool_dispatch.py` didn't have to change.
- **A topic tree counts for the tags it returned values for.** A model can ask for the values. A tree
  without them still counts for nothing.
- **For a query, the units in the rows count, and the units it names only if the rows name none.**
- **A search for a unit the plant doesn't have says so** and lists the units. Before, part of a name
  matched, such as `RawWater`.
- `audit-mcp/topology.py` is new: the same shim the other services have.
- Two unused search functions in `session_store.py` are gone. They had the old search by part of a name.
