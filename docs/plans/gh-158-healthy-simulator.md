# Plan: With no fault set, the simulated plant is healthy

Issue: #158 · Status: done · Accepted: 2026-12-29

## Intent
A plant with every fault mode at `normal` should be diagnosed as Normal. Today its equipment stops and
starts at random, and its readings leave their normal ranges by themselves.

## What reading the code found
- **Each `Running` signal flips by chance** (0.5% or 1% per 2-second tick), whatever the flow does.
- **HighService_02 and UV_02 are set to start stopped**, but still report flow and intensity.
- **The numbers drift too, which the issue doesn't mention.** They wander over the whole simulated
  range, such as a flow of 0–500 against a normal 200–450. Over three simulated days with no fault,
  some reading was out of range all the time; RawWater_01's flow was out 55% of it.

## Decisions
1. **Equipment runs unless told otherwise.** `flip` becomes 0 and the two `initial: false` overrides go.
2. **A number wanders inside its normal range**, at least 5% away from both limits. `instances.py` takes
   the narrower of `simulator.yaml`'s range and `topology.yaml`'s `normal_range`.
3. **Only a fault or a setpoint takes a reading out of range.**

## Files that change
- `simulator/instances.py`: the range a signal may wander in
- `simulator.yaml`, `simulator-wtp2.yaml`: `flip` and `initial`
- `tests/test_simulator_healthy.py` (new, committed first, fails today)
- `tests/test_phase8_simulator.py`: four tests pin the old behavior and change with it
  - `test_high_service_02_starts_stopped` and `test_uv_02_starts_stopped`: they now run
  - `test_high_service_pressure_override` and `test_finished_water_turbidity_override`: the limits
    are now inside the normal range
- `README.md`: alarms come only from faults and setpoints

## Order of work
1. Change the four tests, then lock the tests.
2. `instances.py` and the two configs.
3. README, and a run of the real stack.

## Risks
- **Alarms stop coming by themselves.** Anyone showing reactive mode has to set a fault first, as the
  README's demos already do.
- **A fault becomes harder to see.** Checked by the last item under Proof.
- **`level_sensor_fault` raises an alarm only if the level is already near a limit.** Its noise is ±20
  points around a level that starts near 50, in a normal range of 20–90. The fix makes
  this rarer: set 12 hours after a start, it left the range within 5 minutes in 39 of 80 trial runs,
  against 51 today; right after a start in 0 against 2. The agents still see the jumps.
- **Old data stays.** InfluxDB still holds the drifting readings, so the Historian can mention them
  until they are outside its window.

## Rejected alternatives
- Only steady `Running`: the plant would still leave its normal ranges with no fault.
- Keep two units on standby with no flow: the monitor doesn't look at `Running`, so a stopped pump's
  zero flow is a lasting alarm. That needs a standby state in the framework first.
- Type narrower ranges into `simulator.yaml`: they would repeat `topology.yaml` and drift from it.

## Proof
- `tests/test_simulator_healthy.py` passes: 12 simulated hours for each plant's config, every unit
  running and every number in range.
- A diagnosis of the running stack with no fault says Normal.
- Every fault mode except `level_sensor_fault` takes a reading out of its normal range within 100
  seconds (true for the trial version of this fix).
- `scripts/verify.sh` ends with `VERIFY OK`

## Changes during build
None.
