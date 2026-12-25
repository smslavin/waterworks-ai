"""Old readings are never shown to an agent as current (gh-128).

A broker keeps the last message on a topic for as long as it runs, so a dead
sensor still has a value. mqtt__scan marks that copy "retain": true, and since
mqtt-mcp 1.0.8 also "quality": "uncertain"."""

import asyncio
import json

import pytest

import claude_loop
import multi_agent_loop


def _running(type_, unit, value, retain=False, quality=None):
    return {
        "topic": f"Plant/WTP/{type_}/{unit}/Running",
        "last_value": value,
        "retain": retain,
        "quality": quality or ("uncertain" if retain else "good"),
    }


@pytest.fixture
def states(monkeypatch):
    """Run the real scan-to-prompt path: (single-agent text, text per unit list)."""

    def run(entries):
        async def scan(tool, args):
            return json.dumps({"entries": entries})

        monkeypatch.setattr(claude_loop, "call_mcp_tool", scan)
        monkeypatch.setattr(claude_loop, "_process_state_cache", None)
        monkeypatch.setattr(claude_loop, "_unit_running", {})
        return asyncio.run(claude_loop._fetch_process_state())

    return run


@pytest.mark.parametrize("quality", ["uncertain", "good"])  # 1.0.8, and before it
@pytest.mark.parametrize("value", [1.0, 0.0])
def test_a_retained_running_value_is_neither_running_nor_stopped(
    states, quality, value
):
    text = states(
        [
            _running("Pump", "RawWater_01", value, retain=True, quality=quality),
            _running("Pump", "RawWater_02", 1.0),
        ]
    )
    pumps = text.splitlines()
    assert "RawWater_01" not in pumps[0]
    assert [x for x in pumps if "RawWater_01" in x][0].strip().startswith("No live")
    assert (
        claude_loop.running_state_for(["RawWater_01", "RawWater_02"])
        == "Running: RawWater_02  No live reading: RawWater_01"
    )


def test_a_bad_running_value_is_not_used(states):
    states([_running("Pump", "RawWater_01", 1.0, quality="bad")])
    assert claude_loop.running_state_for(["RawWater_01"]) == (
        "No live reading: RawWater_01"
    )


def test_a_live_uncertain_value_is_still_live(states):
    # The spec also calls a live value outside its engineering range uncertain.
    states([_running("Pump", "RawWater_01", 1.0, quality="uncertain")])
    assert claude_loop.running_state_for(["RawWater_01"]) == "Running: RawWater_01"


def test_a_unit_missing_from_the_scan_has_no_live_reading(states):
    text = states([_running("Pump", "RawWater_01", 1.0)])
    assert "Stopped" not in text
    assert "UV_01" in text
    assert claude_loop.running_state_for(["RawWater_01", "RawWater_02"]) == (
        "Running: RawWater_01  No live reading: RawWater_02"
    )


def test_a_unit_without_a_running_attribute_is_left_out(states):
    text = states([_running("Pump", "RawWater_01", 1.0)])
    assert "Clarifier_01" not in text
    assert claude_loop.running_state_for(["Clarifier_01", "FinishedWater_01"]) == ""


def test_a_failed_scan_says_nothing_about_units(states):
    assert "unavailable" in states([])
    assert claude_loop.running_state_for(["RawWater_01"]) == ""


@pytest.mark.parametrize(
    "prompt",
    [
        lambda: claude_loop.build_system_prompt("", ""),
        lambda: multi_agent_loop._SPECIALIST_TOOL_GUIDANCE,
    ],
    ids=["single-agent", "specialist"],
)
def test_agents_that_read_mqtt_are_told_what_an_old_reading_is(prompt):
    text = prompt()
    assert '"retain": true' in text
    assert '"uncertain"' in text
    assert "no live reading" in text
    assert "newest InfluxDB point" in text


def test_the_historian_is_told_when_data_stopped():
    historian = next(
        s for s in multi_agent_loop.SPECIALISTS if s["name"] == "historian"
    )
    assert "newest InfluxDB point" in historian["system"]
    assert '"retain"' not in historian["system"]
