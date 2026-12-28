# Plan: Stop the reactive monitor from raising alarms on old readings

Issue: #147 · Status: done · Accepted: 2026-12-28

## Intent
The monitor treats a value the broker retained, or the last value of a signal that has gone silent, as
the present. It should judge live readings only, and say when a unit has none.

## What reading and testing the code found
All reproduced by calling `chat-ui/monitor.py` with a stubbed clock.

- **Retained values count as live.** One is enough for `status_level()` to return `Anomaly Detected`.
- **A violation never ends by itself.** After a day of silence the status is the same. A retained value
  redelivered on reconnect then queues an event with `duration_seconds: 86400`.
- **Old events are replayed when reactive mode is turned on** (not in the issue). The monitor queues
  events while nothing reads them. A comment says old ones aren't replayed, but a full queue drops the
  *new* ones. After a 4-minute fault and an hour of normal readings, the first event delivered was
  still the fault.
- **What it costs today.** Deadband checks every event against InfluxDB, and the bridge skips retained
  values, so it should find no violation and suppress. That check is a model's decision and costs a
  call each time. `status_heartbeat.py` also runs a full diagnosis when the level changes.
- **Live signals are frequent.** The simulator publishes every tag every 2 seconds, retained.

## Decisions
1. **Ignore retained messages**, as `mqtt-influx-bridge` does. A live fault is still caught after a
   restart, at the next publish.
2. **A signal is silent after `SIGNAL_SILENT_AFTER` seconds without a live message; default 60.** This
   answers the issue's first question. The monitor can't know a tag's publish rate, so it is a setting:
   it must be longer than the slowest tag's interval. `0` turns the limit off, for a plant whose
   devices publish only on change.
3. **A violation on a silent signal is dropped.** If the signal comes back out of range, a new violation
   starts, and `REACTIVE_MIN_DURATION` counts from there. The gap never counts as fault time.
4. **A unit with no live message on any of its tags makes the level at least `Anomaly Detected`**, as
   the spec says for a unit with no live reading. Boolean tags such as `Running` count as signs of
   life. The clock starts when the monitor does, so the first 60 seconds look as they do today.
5. **A silent unit queues no event.** This answers the second question. Deadband checks a value against
   a limit and has none here. The level change already makes the heartbeat run one real diagnosis, and
   its specialists report the missing data.
6. **Turning reactive mode on discards events queued before.** A fault that persists queues a new one
   within `REACTIVE_MIN_DURATION`.

## Files that change
- `chat-ui/monitor.py`
  - `_on_message()`: return on `msg.retain`; note when each unit was last heard, before the check that
    skips unwatched attributes; keep `last_seen` in each violation and restart one that went silent.
  - `status_level()`: drop violations on silent signals, then apply decision 4. All under
    `_window_lock`. An entry without `last_seen` counts from its `violation_start`.
  - `_init_state()`: the last-heard times and the start time.
  - `events()`: empty the queue first. Correct the queue comment in `__init__`.
  - Read `SIGNAL_SILENT_AFTER`.
- `tests/test_monitor_old_readings.py` (new): the tests under Proof.
- `tests/test_monitor_errors.py`: `_FakeMsg` gets `retain = False`, which every paho message has. No
  assertion changes.
- `.env.example`, `README.md` (settings table), `docs/ARCHITECTURE.md` (what the monitor tracks).

`deadband.py`, `reactive_loop.py`, `status_heartbeat.py` and the frontend don't change.

## Other repos
- fieldworks-spec: at its next release, drop this gap from the Compatibility row. Nothing now.

## Order of work
1. The failing tests and the `_FakeMsg` change, committed and locked (`fix-bug`).
2. Decisions 1 and 3, then 4, then 6. `scripts/verify.sh` after each.
3. Settings and docs.
4. The live check, on scratch data and with `AUDIT_LOG_PATH` set.
5. Draft PR with `Closes #147`.

## Risks
- **A slow tag keeps restarting its violation**, so its fault is never reported, if it publishes less
  often than the limit. The setting's comment and the README say so. 60 seconds is 30 publishes here.
- **A silent unit hides a later warning elsewhere.** The heartbeat reacts to a *change* of level, and
  the level is already `Anomaly Detected`. Two warnings hide each other the same way today, and the
  hourly check still runs. A critical violation still changes the level, and reactive events don't
  depend on it.
- **The broker is down**: after 60 seconds the level becomes `Anomaly Detected` and the heartbeat runs
  one diagnosis. That is right, since nothing is known about the plant.
- **Two threads use the new state.** It stays under the lock that already guards the window.

## Rejected alternatives
- **Only ignore retained values**: a sensor that dies out of range would still show a fault forever.
- **Learn each tag's publish rate**: more state and more ways to be wrong than one setting.
- **Queue an event for a silent unit**: Deadband can't judge it, and needs its own design.
- **A timer that expires violations**: checking on read and on the next message gives the same answers
  without a third thread.
- **Rely on Deadband to suppress**: it costs a model call per event, and it isn't certain.

## Proof
- `tests/test_monitor_old_readings.py`, with a stubbed clock:
  - a retained out-of-range value changes nothing, and a retained normal one doesn't clear a violation
  - a violation ends when its signal goes silent, and the silent time isn't in the next `duration_seconds`
  - a unit silent on all tags gives `Anomaly Detected`; one that still sends `Running` doesn't
  - a critical violation elsewhere still gives `Fault Detected`
  - a new monitor is `Normal` until the limit passes; with `SIGNAL_SILENT_AFTER=0` nothing goes silent
  - a live fault queues its event as soon as today, also right after a retained value
  - events queued before `events()` is read aren't delivered; later ones are
- Live, without model calls: with the simulator stopped on an injected fault, a new monitor on the real
  broker receives the retained values and queues no event. Started again, it queues one within about
  35 seconds.
- `scripts/verify.sh` ends with `VERIFY OK`.

## Changes during build
- The live check used a throwaway MQTT broker on another port, not the Mosquitto container: Docker
  wasn't running. The simulator, the monitor and MQTT were real. It set the limit to 8 seconds to
  keep the check short.
