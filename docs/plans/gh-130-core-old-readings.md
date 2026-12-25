# Plan: Use core's old-reading rules instead of our own

Issue: #130 · Status: done · Accepted: 2026-12-25

## Intent
fieldworks-core 1.10.0 provides the old-reading rule and notes that #128 added here. Use core's,
delete ours, and read `stale` instead of MQTT's `retain`, so one rule applies (spec v0.8).

## What reading the code found
- **A plant with its own topic root would lose the notes.** Core matches readings to units by the
  full tag IDs in `tag_bindings`. Eastside publishes under `Plant/WTP2`, but its topology.yaml
  binds `Plant/WTP/...`. Nothing would match, and the notes would be empty without any error. Our
  code avoids this by reading only the last three topic segments.
- **Those bindings are wrong there already.** The spec says a binding is the tag's ID on the
  protocol surface, and the graph is seeded from them.
- **An mqtt-mcp before 1.0.8 calls a retained value `good` and sends no `stale`**, so core counts
  it as live. Our `retain` check catches that today. This machine still has 1.0.8.

## Decisions (the issue's open questions)
- **Warn about an old mqtt-mcp, and don't work around it.** If a scan's entries have no `stale`,
  chat-ui logs one warning naming the version to install. The README requires 1.1.0. Our own two
  checks treat a missing `stale` as not live, so the running state shows "No live reading" for
  every unit, which is hard to miss.
- **Drop the InfluxDB hint.** Core's general text says the same, and its model runs passed with
  it alone against InfluxDB results.
- **Fix the bindings when the topology loads.** If `PLANT_TOPIC_ROOT` is set, `topology.load()`
  puts it in front of each binding's last three segments. topology.yaml stays one file for every
  plant.

## Files that change
- `topology.py`: the root in `load()`, as above. It covers every service that loads the topology.
- `chat-ui/claude_loop.py`
  - `DATA_STOPPED` and `READING_QUALITY` go. The prompt uses core's `OLD_READINGS_INSTRUCTION`.
  - `_parse_scan_entries()`: a Running value is live only with `stale: false` and quality not
    `bad`. It logs the old-adapter warning, once per process.
- `chat-ui/multi_agent_loop.py`
  - `_OldReadings` goes. Each question gets one `LiveSignals(_topology)`. It sees every tool
    result before it is shortened. `specialist_note()` goes beside the tool results and into the
    FINDINGS retry, and `orchestrator_note()` into Cascade's input. The saved status still
    follows Cascade when that note isn't empty.
  - `_SPECIALIST_TOOL_GUIDANCE` drops our rule, since core's prompt has it. The Historian gets
    `STOPPED_DATA_INSTRUCTION`.
  - `_has_live_value()` and the follow-up prompt use `stale` instead of `retain`.
- `chat-ui`, `enterprise/orchestrator`, `enterprise/diagnose_plant_mcp` (`requirements.txt` and
  `pyproject.toml`): chat-ui needs `fieldworks-core>=1.10.0`. The enterprise services don't use the
  new parts and stay as they are.
- `tests/test_uncertain_readings.py`: scan entries gain `stale`. The behavior tests stay. Tests of
  `_OldReadings` itself go, because core has them. `tests/test_follow_up_readings.py` and
  `tests/test_mqtt_tool_guidance.py`: entries gain `stale`.
- `tests/test_topology_root.py` (new).
- `README.md`: adapters 1.1.0. `docs/ARCHITECTURE.md`: the old-readings and follow-up paragraphs.
  `CLAUDE.md`: the adapter version.

## Other repos
None. adapters 1.1.0, core 1.10.0 and spec v0.8 are released.

## Order of work
1. `topology.load()` and its test. `scripts/verify.sh` after each step.
2. Move to core 1.10.0. Replace the prompts and `_OldReadings`.
3. `stale` in the running state and follow-up reads, and the warning.
4. Docs.
5. Model runs, then the live check with the published adapters.
6. Review against `REVIEW.md`, then a draft PR with `Closes #130`.

## Risks
- **A binding that doesn't match gives no note, silently.** A test checks that the bindings match
  the topics the simulator publishes, for the default root and for `Plant/WTP2`.
- **Only a new or rebuilt graph gets Eastside's corrected tag IDs.** memory-mcp seeds an empty
  graph and leaves an existing one alone, so Eastside's keeps its old IDs until it is rebuilt.
  Checked with scratch graphs, not the real one.
- **chat-ui is upgraded before mqtt-mcp.** Every unit shows "No live reading", follow-ups keep the
  last status, and the log says why. Wrong in the safe direction, except that a retained value from
  before 1.0.8 still gets no note.
- **Core's wording differs from ours.** Core's own runs passed 55 of 55. The runs here repeat the
  cases in both modes with the real prompts.

## Rejected alternatives
- **Fill in `stale` from `retain` for old adapters**: keeps the MQTT rule here for good, to spare
  one `cargo install`.
- **A separate topology.yaml per plant**: two copies of 33 bindings that differ only in the root.
- **Match on the last three segments in core**: core can't assume any plant's topic layout.
- **Rewrite only what `LiveSignals` sees**: the bindings would stay wrong for everything else.

## Proof
- `scripts/verify.sh` ends with `VERIFY OK`.
- No `READING_QUALITY`, `DATA_STOPPED` or `_OldReadings` left, and `retain` is read only in
  mqtt-influx-bridge, which gets it from the broker.
- Each Specialist's prompt has the old-reading rule exactly once.
- Model runs, 5 per case, in both modes: healthy, faulty, silent with normal and with fault values,
  one old signal, live but `uncertain`. All give the spec's status, and silent units 0.3 or lower.
- Live, with mqtt-mcp 1.1.0 from crates.io, in both modes: a pump that stops publishing is Anomaly
  Detected at 0.3 or lower, and one that comes back is judged on its live values. The audit log
  goes to a scratch file.
- With mqtt-mcp 1.0.8, the warning appears once.

## Changes during build
- The graph risk was wrong and is corrected above: an existing graph is never re-seeded.
- `chat-ui/uv.lock` changed too, for core 1.10.0.

Results:
- Model runs: 60 of 60, 5 per case, for the single agent and a specialist. Silent units got 0.2
  to 0.3.
- Live, mqtt-mcp 1.1.0, RawWater_01 silent: Anomaly Detected at 0.3 from the single agent and from
  Intake, which covers the pump. Cascade also said Anomaly Detected. Distribution, Treatment and
  the Historian said the same at 0.75 to 0.85: the notes for a unit go only to its own area's
  specialist. #128's live check had the same.
- Live, pump back: both modes read it as healthy now. Multi-agent said Normal. The single agent said
  Anomaly Detected at 0.6 because of faults logged earlier that evening.
- mqtt-mcp 1.0.8: one warning over four questions.
- The real audit log, metrics and `data/` were unchanged after the live check.
