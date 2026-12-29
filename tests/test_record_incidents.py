"""An incident is recorded on the units a finding is about (gh-137, gh-141).

Each specialist answers for its whole area. Its finding lists the affected
units; the text also names the healthy ones, so it doesn't decide.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fieldworks.agents import specialist_question

import multi_agent_loop
from session_units import SessionUnits

QUESTION = "Please diagnose RawWater_01."


def _answer(status="Fault Detected", units="UV_01", confidence=0.9):
    line = "" if units is None else f"Affected units: {units}\n"
    return (
        "UV_01 intensity is 8%. UV_02 and Clarifier_01 are within limits.\n\n"
        f"FINDINGS:\nStatus: {status}\nConfidence: {confidence}\n{line}"
        "Key observations:\n- UV_01 lamp failure; UV_02 is healthy"
    )


class _Model:
    """A specialist model that gives one answer, without calling a tool."""

    def __init__(self, text):
        self.text, self.asked = text, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    @asynccontextmanager
    async def _stream(self, **kwargs):
        self.asked.append(kwargs["messages"][0]["content"])

        async def text():
            yield self.text

        async def final():
            usage = dict.fromkeys(
                (
                    "input_tokens",
                    "output_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                ),
                1,
            )
            return SimpleNamespace(
                stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text=self.text)],
                usage=SimpleNamespace(**usage),
            )

        yield SimpleNamespace(text_stream=text(), get_final_message=final)


@pytest.fixture
def diagnose(monkeypatch):
    """Runs one specialist on a fixed answer."""

    def run(text, specialist="treatment", reply='{"incident_id": "i1"}'):
        calls = []

        async def call(tool, args):
            calls.append((tool, args))
            if tool == "memory__get_specialist_memory":
                return ""
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setattr(multi_agent_loop, "call_mcp_tool", call)
        monkeypatch.setattr(multi_agent_loop.metrics, "log_turn", lambda **k: None)
        model, queue = _Model(text), asyncio.Queue()
        units = SessionUnits(multi_agent_loop._topology)
        config = next(
            s for s in multi_agent_loop.SPECIALISTS if s["name"] == specialist
        )
        asyncio.run(
            multi_agent_loop._run_specialist(
                config, QUESTION, model, [], "s1", "m", queue, units
            )
        )
        events = []
        while not queue.empty():
            events.append(queue.get_nowait())
        return SimpleNamespace(
            incidents=[a for t, a in calls if t == "memory__record_incident"],
            memory=[a for t, a in calls if t == "memory__append_specialist_memory"],
            done=next(e for e in events if e and e["type"] == "specialist_done"),
            asked=model.asked[0],
            affected=units.affected,
        )

    return run


def test_only_the_affected_unit_gets_the_incident(diagnose):
    text = _answer()
    ran = diagnose(text)
    assert ran.incidents == [
        {
            "session_id": "s1",
            "equipment_id": "UV_01",
            "diagnosis": text[-500:],
            "confidence": 0.9,
            "status": "fault_detected",
            "fault_mode_id": "",
        }
    ]
    assert ran.done["units"] == ["UV_01"]
    assert ran.affected == ["uv_1"]  # the session summary holds IDs (gh-146)


@pytest.mark.parametrize(
    "units, expected",
    [
        ("UV_01, Clarifier_01", ["UV_01", "Clarifier_01"]),
        ("uv_01", ["UV_01"]),
        ("uv_1", ["UV_01"]),  # its topology.yaml ID
        ("UV_01, uv_1", ["UV_01"]),
    ],
)
def test_units_are_matched_by_name_or_id(diagnose, units, expected):
    ran = diagnose(_answer(units=units))
    assert [i["equipment_id"] for i in ran.incidents] == expected
    assert ran.done["units"] == expected


@pytest.mark.parametrize("other", ["RawWater_01", "the lamp"])
def test_a_unit_outside_the_area_is_dropped_and_logged(diagnose, caplog, other):
    ran = diagnose(_answer(units=f"{other}, UV_01"))
    assert [i["equipment_id"] for i in ran.incidents] == ["UV_01"]
    [line] = [r.getMessage() for r in caplog.records if other in r.getMessage()]
    assert "s1" in line and "treatment" in line


@pytest.mark.parametrize("units", [None, "none", "RawWater_01"])
def test_without_affected_units_nothing_is_recorded(diagnose, caplog, units):
    ran = diagnose(_answer(units=units))
    assert ran.incidents == []
    assert ran.done["units"] == []
    lines = [r.getMessage() for r in caplog.records]
    assert any("s1" in m and "no incident" in m for m in lines)


def test_a_normal_finding_records_nothing(diagnose, caplog):
    ran = diagnose(_answer("Normal", "UV_01"))
    assert ran.incidents == ran.memory == ran.affected == ran.done["units"] == []
    assert not [r for r in caplog.records if "no incident" in r.getMessage()]


def test_a_finding_writes_nothing_to_specialist_memory(diagnose):
    """Only an operator's saved insight goes there (gh-143)."""
    assert diagnose(_answer()).memory == []


@pytest.mark.parametrize(
    "reply", ["Error: no unit in the graph is called 'UV_01'", OSError("gone")]
)
def test_a_failed_recording_is_logged_and_the_next_unit_still_tried(
    diagnose, caplog, reply
):
    caplog.set_level(logging.ERROR)
    ran = diagnose(_answer(units="UV_01, UV_02"), reply=reply)
    assert len(ran.incidents) == 2
    errors = [r.getMessage() for r in caplog.records if "not recorded" in r.message]
    assert len(errors) == 2
    assert "s1" in errors[0] and "UV_01" in errors[0] and str(reply) in errors[0]


def test_an_area_specialist_is_told_its_part_and_the_historian_is_not(diagnose):
    part = specialist_question(QUESTION, "treatment", multi_agent_loop._topology)
    assert diagnose(_answer()).asked.startswith(part)
    asked = diagnose(_answer(units="none"), "historian").asked
    assert asked.startswith(QUESTION) and "goes to every Specialist" not in asked


def test_the_historian_records_nothing(diagnose, caplog):
    ran = diagnose(_answer(), "historian")
    assert ran.incidents == [] and ran.done["units"] == []
    assert not [r for r in caplog.records if "no incident" in r.getMessage()]


def test_the_historian_is_told_about_the_incident_history():
    prompt = multi_agent_loop._HISTORIAN_SYSTEM
    assert "memory__get_equipment_history" in prompt
    assert "InfluxDB only" not in prompt
    # Without this, a healthy pump with old incidents was reported as faulty.
    assert "only the newest trend data decides it" in " ".join(prompt.split())
