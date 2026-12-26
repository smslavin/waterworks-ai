"""An incident is recorded for the units its diagnosis names (gh-137).

Each specialist used to record one copy per unit in its area, whatever the
text said, and nobody saw a recording fail.
"""

import asyncio
import logging

import pytest

import multi_agent_loop

UNITS = ["RawWater_01", "RawWater_02"]


@pytest.fixture
def record(monkeypatch):
    """Records a diagnosis for the intake units; returns the calls made."""

    def run(text, reply='{"incident_id": "i1"}'):
        calls = []

        async def call(tool, args):
            calls.append((tool, args))
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setattr(multi_agent_loop, "call_mcp_tool", call)
        asyncio.run(
            multi_agent_loop._record_incidents(
                "s1", "intake", UNITS, "Fault Detected", 0.9, text
            )
        )
        return calls

    return run


def test_only_the_named_unit_gets_the_incident(record):
    [(tool, args)] = record("**rawwater_01** has lost suction.")
    assert tool == "memory__record_incident"
    assert args == {
        "session_id": "s1",
        "equipment_id": "RawWater_01",
        "diagnosis": "**rawwater_01** has lost suction.",
        "confidence": 0.9,
        "status": "fault_detected",
        "fault_mode_id": "",
    }


def test_every_named_unit_gets_one(record):
    calls = record("RawWater_01 is down; RawWater_02 carries the load.")
    assert [args["equipment_id"] for _, args in calls] == UNITS


def test_a_longer_name_is_another_unit(record):
    assert record("RawWater_011 is down.") == []


def test_the_whole_answer_counts_and_its_end_is_saved(record):
    # Specialists often close with "the pump", having named it above.
    [(_, args)] = record("RawWater_01 is down. " + "x" * 500)
    assert args["equipment_id"] == "RawWater_01"
    assert args["diagnosis"] == "x" * 500


def test_a_diagnosis_that_names_no_unit_is_logged_not_recorded(record, caplog):
    caplog.set_level(logging.INFO)
    assert record("The MQTT broker is unavailable.") == []
    [line] = [r.getMessage() for r in caplog.records if "s1" in r.getMessage()]
    assert "intake" in line and "no unit" in line


@pytest.mark.parametrize(
    "reply", ["Error: no unit in the graph is called 'RawWater_01'", OSError("gone")]
)
def test_a_failed_recording_is_logged_and_the_next_unit_still_tried(
    record, caplog, reply
):
    assert len(record("RawWater_01 and RawWater_02 are down.", reply)) == 2
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 2
    assert "s1" in errors[0] and "RawWater_01" in errors[0]
    assert str(reply) in errors[0]


def test_the_historian_is_told_about_the_incident_history():
    prompt = multi_agent_loop._HISTORIAN_SYSTEM
    assert "memory__get_equipment_history" in prompt
    assert "InfluxDB only" not in prompt
    # Without this, a healthy pump with old incidents was reported as faulty.
    assert "only the newest trend data decides it" in " ".join(prompt.split())
