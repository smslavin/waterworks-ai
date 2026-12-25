# Plan: Treat old readings as old, not current

Issue: #128 · Status: done · Accepted: 2026-12-25

## Intent
mqtt-mcp 1.0.8 marks a value `uncertain` when the broker has only an old retained copy, but nothing
tells the agents what that means. No agent should present such a value as the current state, or base
a status on it.

## What the code does today
1. **Prompts.** First-turn specialists, the Historian and single-agent mode have no rule about
   `quality` or `retain`. Only Cascade's follow-up prompt has one (#125).
2. **Running state.** `_parse_scan_entries()` ignores `retain`, so a pump that stopped publishing is
   listed as running. `running_state_for()` also calls every unit it knows nothing about Stopped,
   including clarifiers and tanks, which have no Running attribute. Skipping old values without
   fixing that would turn "wrongly running" into "wrongly stopped".
3. **InfluxDB.** `mqtt-influx-bridge` writes retained messages like any other, and InfluxDB stamps
   them with the time of arrival. Each time the bridge connects, a dead sensor gets a point that
   looks new. An agent that distrusts the scan and checks InfluxDB would be told the value is
   current.

## Decisions (the issue's open questions)
- **The rule lives in waterworks for now.** Every Fieldworks host has the gap, so it belongs in
  fieldworks-core's specialist prompt in the end. This wording has to be tried on real model runs
  first, and this repo is where that happens. An issue for core and the spec follows once it works.
- **A unit with no live reading at all reports `Anomaly Detected`, with Confidence 0.3 or lower.**
  The first observation says there is no live reading, and when the last one was if InfluxDB has it.
  Losing a unit's data is itself outside expected operation, and the spec already ranks an unknown
  status no lower than Anomaly. The old value never decides the status: it can't support Normal or
  Fault Detected. This refines the issue's second outcome.
- **A unit with some live readings is judged on those.** The answer names the attributes with no
  live reading and lowers Confidence.
- **Follow-up turns don't change.** With no live reading they write no verdict and the last status
  stands (#125).
- **No UI change.** The panel shows what the agent says. A stale marker could be a later issue.

## Files that change
- `chat-ui/claude_loop.py`
  - `READING_QUALITY` (new constant): the rule. A reading with `"quality": "uncertain"` or
    `"retain": true` is an old value whatever its timestamp says; `bad` is never used. Checking
    `retain` too covers mqtt-mcp before 1.0.8. If the newest InfluxDB point is minutes old, the data
    stopped then. Then the two status rules above.
  - `_SYSTEM_PROMPT_BASE` includes it.
  - `_parse_scan_entries()` puts a retained or non-`good` `Running` value in a third group, `unknown`.
  - `_format_process_state()` and `running_state_for()` show "No live reading: ...". A unit without a
    Running attribute in the topology is left out; one that has it but isn't in the scan is unknown.
- `chat-ui/multi_agent_loop.py`: `_SPECIALIST_TOOL_GUIDANCE` includes `READING_QUALITY`. The
  Historian, which reads no live values, gets only the InfluxDB sentence.
- `mqtt-influx-bridge/bridge.py`: `on_message()` skips retained messages.
- `tests/test_uncertain_readings.py` (new), `tests/test_bridge_retained.py` (new).
- `docs/ARCHITECTURE.md`: how old values are handled, in the data flow section.

## Other repos
- **fieldworks-core and fieldworks-spec:** none for this change. One issue each afterwards, to move
  the rule into `build_specialist_prompt()` and Part III. Drafted for review once this is merged.

## Order of work
1. Failing tests for the running state, the prompts and the bridge. Commit, then lock (`fix-bug`).
2. Running state and bridge.
3. The prompt rule, then the model runs below. Adjust the wording until they pass.
4. Live check, docs, `scripts/verify.sh`, review against `REVIEW.md`.

## Risks
- **Devices that publish only on change.** A healthy one can look silent, and a unit made only of
  those would report Anomaly Detected. The simulator publishes continuously, so this plant isn't
  affected. A real plant would need a per-tag setting, which is out of scope.
- **Too much caution.** Agents could start hedging about good readings. The model runs include an
  all-live case that must come out as it does today.
- **The bridge skips the retained copy after a reconnect.** At most that loses one value per topic
  published while the bridge was down, and that value would have had the wrong time anyway.
- **More incidents in memory.** An Anomaly for lost data is saved like any other, which is right, but
  a plant with many dead sensors will collect them.

## Rejected alternatives
- **Remove old values from scan results before the agent sees them:** the agent couldn't say which
  readings are missing, or what the last value was.
- **Report Normal, or leave out the verdict:** Normal hides a dead sensor. A specialist without a
  verdict counts as one that failed to answer.
- **A fourth status, "Unknown":** changes the spec, core, the session store and the UI.
- **Make `monitor.py` ignore retained values too:** a real alarm that was already active when chat-ui
  started would be missed on a device that publishes only on change. A false alarm is the safer
  mistake.

## Proof
- Unit tests:
  - A retained `Running` value is listed as "No live reading", never as running or stopped, both with
    1.0.8's `uncertain` and with an older version's `good` plus `retain: true`.
  - A clarifier isn't listed as stopped.
  - The rule is in the specialist and single-agent prompts, and the Historian's InfluxDB sentence is
    in its prompt.
  - The bridge writes a live message and skips a retained one.
- Model runs with prepared scan results, 3 per case for a specialist and single-agent mode: all live
  and healthy (Normal), all live with a fault (Fault Detected), one unit all old (Anomaly Detected,
  Confidence 0.3 or lower, old value not called current), one attribute old (status from the live
  ones, gap named).
- Live, in both modes, on scratch copies of the data: stop RawWater_01's messages while the others
  continue, diagnose it, and see the lost readings reported. Restore them and see a normal diagnosis.
- `scripts/verify.sh` ends with `VERIFY OK`.

## Changes during build
- **A live value can be `uncertain`.** The spec also uses it for a live value outside its engineering
  range, so a scan entry with `retain: false` is used and called doubtful. Only `retain: true`, or an
  `uncertain` `read_tag` result, is old.
- **The host names the silent units.** With the rule only in the system prompt, the specialist model
  (Haiku) still reported a fault or too much confidence for most dead pumps. `_OldReadings` adds a
  note after a specialist's tool results and in the fallback that rebuilds a missing FINDINGS block.
  Raw tool results, the UI and the audit log don't change.
- **Cascade gets a note too, and the session record follows its status.** In the live check the
  Historian reported the pump's past fault, and both the summary and the saved record took it as
  current.
- **Unit names are matched with their type.** The live check called FinishedWater_01 silent because a
  leftover `Tank/FinishedWater_01` topic hid the live `StorageTank/FinishedWater_01` one.
- **The live check's last step gave Anomaly Detected, not Normal.** With the pump back, both modes used
  its live readings, and also reported the flow collapse from minutes earlier.
