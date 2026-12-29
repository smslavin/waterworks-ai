"""gh-147: the monitor judges live readings only. A value the broker retained,
the last value of a silent signal, and an event queued while nobody was
listening are all old, and none of them may raise an alarm."""

import asyncio
import types

import pytest

import monitor

LIMIT = 60.0


@pytest.fixture
def clock(monkeypatch):
    now = types.SimpleNamespace(t=1_000_000.0)
    monkeypatch.setattr(monitor, "time", types.SimpleNamespace(time=lambda: now.t))
    monkeypatch.setattr(monitor, "SIGNAL_SILENT_AFTER", LIMIT, raising=False)
    return now


class _Plant:
    """A monitor, and the messages its broker would deliver."""

    def __init__(self, clock):
        self.clock = clock
        self.monitor = monitor.AnomalyMonitor("localhost:1883", "http://unused")
        self.monitor._loop = types.SimpleNamespace(
            call_soon_threadsafe=lambda fn, *args: fn(*args)
        )

    def send(self, unit, attribute, payload, retain=False):
        self.monitor._on_message(
            None,
            None,
            types.SimpleNamespace(
                topic=f"Plant/WTP/Type/{unit}/{attribute}",
                payload=str(payload).encode(),
                retain=retain,
            ),
        )

    def bad(self, key, retain=False):
        lo, hi = monitor._NORMAL_MAP[key]["normal"]
        self.send(*key, hi + (hi - lo), retain)

    def good(self, key, retain=False):
        lo, hi = monitor._NORMAL_MAP[key]["normal"]
        self.send(*key, (lo + hi) / 2, retain)

    def others_live(self, *silent_units):
        for key in monitor._NORMAL_MAP:
            if key[0] not in silent_units:
                self.good(key)

    @property
    def level(self):
        return self.monitor.status_level()

    @property
    def queued(self):
        return self.monitor._queue.qsize()


@pytest.fixture
def plant(clock):
    return _Plant(clock)


KEY = next(iter(monitor._NORMAL_MAP))
UNIT = KEY[0]
OTHER = next(k for k in monitor._NORMAL_MAP if k[0] != UNIT)


def _fault(plant, clock, seconds, key=KEY):
    """A live fault, published every 2 seconds like the simulator's."""
    for _ in range(int(seconds / 2)):
        plant.bad(key)
        clock.t += 2


# ── retained values ───────────────────────────────────────────────────────────


def test_a_retained_value_starts_no_violation(plant, clock):
    plant.bad(KEY, retain=True)
    assert plant.level == "Normal"
    clock.t += 31
    plant.bad(KEY, retain=True)
    assert plant.queued == 0


def test_a_retained_value_clears_no_violation(plant, clock):
    plant.bad(KEY)
    for _ in range(10):
        clock.t += 2
        plant.good(KEY, retain=True)
    assert plant.level == "Anomaly Detected"


def test_a_live_fault_after_a_retained_value_is_reported_as_fast(plant, clock):
    plant.bad(KEY, retain=True)
    _fault(plant, clock, 30)
    assert plant.queued == 0
    plant.bad(KEY)
    assert plant.queued == 1
    assert plant.monitor._queue.get_nowait()["duration_seconds"] == 30


# ── silent signals ────────────────────────────────────────────────────────────


def test_a_violation_ends_when_its_signal_goes_silent(plant, clock):
    plant.bad(KEY)
    clock.t += LIMIT + 1
    plant.others_live(UNIT)
    plant.send(UNIT, "Running", 1)  # the unit is alive, this signal isn't
    assert plant.level == "Normal"


def test_silent_time_is_not_fault_time(plant, clock):
    plant.bad(KEY)
    clock.t += 3600
    plant.bad(KEY)
    assert plant.queued == 0
    clock.t += 2
    _fault(plant, clock, 28)
    plant.bad(KEY)
    assert plant.monitor._queue.get_nowait()["duration_seconds"] == 30


def test_a_silent_unit_is_an_anomaly_but_queues_nothing(plant, clock):
    clock.t += LIMIT + 1
    plant.others_live(UNIT)
    assert plant.level == "Anomaly Detected"
    assert plant.queued == 0
    plant.good(KEY)
    assert plant.level == "Normal"


def test_a_unit_that_only_sends_running_is_not_silent(plant, clock):
    clock.t += LIMIT + 1
    plant.others_live(UNIT)
    plant.send(UNIT, "Running", 0)
    assert plant.level == "Normal"


def test_a_retained_value_is_no_sign_of_life(plant, clock):
    clock.t += LIMIT + 1
    plant.others_live(UNIT)
    plant.good(KEY, retain=True)
    plant.send(UNIT, "Running", 1, retain=True)
    assert plant.level == "Anomaly Detected"


def test_a_critical_violation_outranks_a_silent_unit(plant, clock, monkeypatch):
    monkeypatch.setitem(monitor._NORMAL_MAP[OTHER], "severity_above", "critical")
    clock.t += LIMIT + 1
    plant.others_live(UNIT)
    plant.bad(OTHER)
    assert plant.level == "Fault Detected"


def test_a_new_monitor_is_normal_until_the_limit_passes(plant, clock):
    assert plant.level == "Normal"
    clock.t += LIMIT - 1
    assert plant.level == "Normal"
    clock.t += 2
    assert plant.level == "Anomaly Detected"


def test_zero_turns_the_limit_off(plant, clock, monkeypatch):
    monkeypatch.setattr(monitor, "SIGNAL_SILENT_AFTER", 0.0)
    clock.t += 86400
    assert plant.level == "Normal"
    plant.bad(KEY)
    clock.t += 86400
    assert plant.level == "Anomaly Detected"
    plant.bad(KEY)
    assert plant.queued == 1


# ── events queued while reactive mode was off ─────────────────────────────────


def test_turning_reactive_on_skips_the_events_queued_before(plant, clock):
    _fault(plant, clock, 120)
    assert plant.queued > 0

    async def first_event():
        events = plant.monitor.events()
        waiting = asyncio.ensure_future(anext(events))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert not waiting.done(), "delivered an event from before"
        _fault(plant, clock, 40, OTHER)
        return await asyncio.wait_for(waiting, 1)

    event = asyncio.run(first_event())
    assert (event["instance_id"], event["attribute"]) == OTHER


def test_an_open_alarm_takes_the_severity_that_arrives(plant, monkeypatch):
    """gh-157: severities can load after the fault began."""
    meta = {**monitor._NORMAL_MAP[KEY], "severity_above": "warning"}
    monkeypatch.setitem(monitor._NORMAL_MAP, KEY, meta)
    plant.others_live()
    plant.bad(KEY)
    assert plant.level == "Anomaly Detected"

    meta["severity_above"] = "critical"
    plant.clock.t += 2
    plant.bad(KEY)
    assert plant.level == "Fault Detected"
