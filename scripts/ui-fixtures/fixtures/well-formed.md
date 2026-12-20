RawWater_01 is running, but its Running flag disagrees with the process data. Flow, pressure and power all show a pump that is moving water.

**Current readings (18:21:30 UTC, good quality)**
- Running: 0
- Flow: 301.0 L/min
- Pressure: 5.16 bar
- Power: 44.37 kW

Flow is back in the normal 200–450 L/min band after the low-flow episode between 17:30 and 17:47. The suction_starvation history (11-22 and 11-26) shows no sign of recurring.

**Recommended follow-up**
- Check the source of the Running tag.
- Watch flow over the next few minutes.

FINDINGS:
Status: Anomaly Detected
Confidence: 0.7
Key observations:
- Running = 0 while flow, pressure and power show the pump moving water.
- Flow is back in the normal band after the 17:30–17:47 low-flow episode.
- No sign of the earlier suction starvation recurring.
- Most likely a faulty or stale Running status tag.
- No control action proposed.
