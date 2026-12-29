"""Old readings are never shown to an agent as current (gh-128).

A broker keeps the last message on a topic for as long as it runs, so a dead
sensor still has a value. mqtt-mcp marks that copy "stale": true. The rule and
the notes are fieldworks-core's (gh-130), which tests their wording; these tests
cover where they go."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

import claude_loop
import multi_agent_loop
from session_units import SessionUnits

from fieldworks.agents import (
    OLD_READINGS_INSTRUCTION,
    STOPPED_DATA_INSTRUCTION,
    LiveSignals,
)


def _running(type_, unit, value, stale=False, quality=None):
    return {
        "topic": f"Plant/WTP/{type_}/{unit}/Running",
        "last_value": value,
        "stale": stale,
        "quality": quality or ("uncertain" if stale else "good"),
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
        monkeypatch.setattr(claude_loop, "_warned_adapter_is_old", False)
        return asyncio.run(claude_loop._fetch_process_state())

    return run


@pytest.mark.parametrize("value", [1.0, 0.0])
def test_an_old_running_value_is_neither_running_nor_stopped(states, value):
    text = states(
        [
            _running("Pump", "RawWater_01", value, stale=True),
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


def test_an_adapter_that_does_not_report_stale_is_warned_about_once(states, caplog):
    entry = _running("Pump", "RawWater_01", 1.0)
    del entry["stale"]
    states([entry])
    assert claude_loop.running_state_for(["RawWater_01"]) == (
        "No live reading: RawWater_01"
    )
    claude_loop._parse_scan_entries(json.dumps({"entries": [entry]}))
    warnings = [r for r in caplog.records if "report `stale`" in r.getMessage()]
    assert len(warnings) == 1


def test_no_warning_about_an_adapter_that_reports_stale(states, caplog):
    states([_running("Pump", "RawWater_01", 1.0)])
    assert not [r for r in caplog.records if "stale" in r.getMessage()]


def test_every_agent_that_reads_mqtt_gets_the_rule_once():
    assert claude_loop.build_system_prompt("", "").count(OLD_READINGS_INSTRUCTION) == 1
    for spec in multi_agent_loop.SPECIALISTS:
        prompt = spec["system"] + multi_agent_loop._SPECIALIST_TOOL_GUIDANCE
        historian = spec["name"] == "historian"
        assert prompt.count(OLD_READINGS_INSTRUCTION) == (0 if historian else 1)
        assert prompt.count(STOPPED_DATA_INSTRUCTION) == 1


# ── the note beside a specialist's readings ──────────────────────────────────


def _signals(unit, live=(), old=()):
    return [
        {
            "topic": f"Plant/WTP/Pump/{unit}/{name}",
            "last_value": 1.0,
            "stale": name in old,
            "quality": "uncertain" if name in old else "good",
        }
        for name in (*live, *old)
    ]


class _Model:
    """A specialist model that scans, then answers without a FINDINGS block."""

    def __init__(self):
        self.asked = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))
        self.messages = SimpleNamespace(create=self._create)

    @asynccontextmanager
    async def _stream(self, **kwargs):
        self.asked.append(kwargs["messages"])
        first = len(self.asked) == 1
        content = (
            [SimpleNamespace(type="tool_use", id="t1", name="mqtt__scan", input={})]
            if first
            else [SimpleNamespace(type="text", text="No data.")]
        )

        async def text():
            if not first:
                yield "No data."

        async def final():
            return SimpleNamespace(
                stop_reason="tool_use" if first else "end_turn",
                content=content,
                usage=SimpleNamespace(
                    input_tokens=1,
                    output_tokens=1,
                    cache_creation_input_tokens=0,
                    cache_read_input_tokens=0,
                ),
            )

        yield SimpleNamespace(text_stream=text(), get_final_message=final)

    async def _create(self, **kwargs):
        self.asked.append(kwargs["messages"])
        return SimpleNamespace(content=[SimpleNamespace(text=" Anomaly Detected")])


def test_a_specialist_sees_the_note_with_its_readings_and_in_the_fallback(monkeypatch):
    scan = json.dumps({"entries": _signals("RawWater_01", old=("Flow",))})

    async def call(tool, args):
        return scan if tool == "mqtt__scan" else ""

    monkeypatch.setattr(multi_agent_loop, "call_mcp_tool", call)
    monkeypatch.setattr(multi_agent_loop.metrics, "log_turn", lambda **k: None)
    monkeypatch.setattr(
        multi_agent_loop.model_params, "assistant_turn", lambda content: content
    )
    model, queue = _Model(), asyncio.Queue()
    units = SessionUnits(multi_agent_loop._topology)
    intake = next(s for s in multi_agent_loop.SPECIALISTS if s["name"] == "intake")
    asyncio.run(
        multi_agent_loop._run_specialist(
            intake, "diagnose", model, [], "s", "m", queue, units
        )
    )
    assert units.examined == ["raw_water_pump_1"]
    _, second, fallback = model.asked
    result, note = second[-1]["content"]
    assert result["content"] == scan  # the reading itself is untouched
    assert note["type"] == "text" and "RawWater_01: no live reading" in note["text"]
    assert "RawWater_01: no live reading" in fallback[0]["content"]


def _multi_agent_run(monkeypatch, stale, cascade_says, historian="Fault Detected"):
    """A real run with stub agents. Returns Cascade's input and the saved status."""
    seen = {}

    async def specialist(config, *args, signals, **kwargs):
        queue = args[5]
        entries = _signals("RawWater_01", **{"old" if stale else "live": ("Flow",)})
        signals.see(json.dumps({"entries": entries}))
        status = historian if config["name"] == "historian" else "Normal"
        await queue.put(
            {
                "type": "specialist_done",
                "specialist": config["name"],
                "status": status,
                "confidence": 0.9,
                "text": "findings",
            }
        )
        await queue.put(None)

    async def cascade(conv, tools, client, session_id, run, *args, **kwargs):
        seen["input"] = conv[-1]["content"]
        run.text = cascade_says
        yield json.dumps({"type": "text", "text": cascade_says})

    async def nothing(*args, **kwargs):
        return []

    mod = multi_agent_loop
    monkeypatch.setattr(mod, "_run_specialist", specialist)
    monkeypatch.setattr(mod, "_cascade_rounds", cascade)
    monkeypatch.setattr(mod, "_fetch_process_state", nothing)
    monkeypatch.setattr(mod, "list_mcp_tools", nothing)
    monkeypatch.setattr(mod, "_log_cascade_turn", lambda *a, **k: None)
    monkeypatch.setattr(
        mod.session_store, "log_session_summary", lambda **k: seen.update(k)
    )

    async def run():
        messages = [{"role": "user", "content": "diagnose"}]
        async for _ in mod.run_multi_agent(messages, "m", api_key="k"):
            pass

    asyncio.run(run())
    return seen["input"], seen["status"]


SUMMARY = "SUMMARY:\nStatus: Anomaly Detected\nOverview: No live data."


def test_a_past_fault_on_a_silent_unit_does_not_set_the_status(monkeypatch):
    text, status = _multi_agent_run(monkeypatch, True, SUMMARY)
    assert "no live reading at all from RawWater_01" in text
    assert status == "Anomaly Detected"


def test_with_live_readings_the_worst_finding_still_sets_the_status(monkeypatch):
    text, status = _multi_agent_run(monkeypatch, False, SUMMARY)
    assert "no live reading" not in text
    assert status == "Fault Detected"


@pytest.mark.parametrize(
    "worst_finding, cascade, saved",
    [
        # What only Cascade saw across areas counts (gh-159).
        ("Normal", "Anomaly Detected", "Anomaly Detected"),
        ("Anomaly Detected", "Fault Detected", "Fault Detected"),
        # No specialist gave a status.
        ("Unknown", "Fault Detected", "Fault Detected"),
        # Cascade playing a finding down doesn't hide it.
        ("Fault Detected", "Normal", "Fault Detected"),
        ("Normal", "Normal", "Normal"),
    ],
)
def test_the_worse_of_cascade_and_the_findings_is_saved(
    monkeypatch, worst_finding, cascade, saved
):
    says = f"SUMMARY:\nStatus: {cascade}\nOverview: Checked."
    _, status = _multi_agent_run(monkeypatch, False, says, historian=worst_finding)
    assert status == saved


def test_without_a_summary_the_worst_finding_is_saved(monkeypatch):
    _, status = _multi_agent_run(monkeypatch, False, "Both pumps run.")
    assert status == "Fault Detected"


# ── leftovers from an old topic layout ───────────────────────────────────────


def _renamed(old_first, signal):
    """A unit's live topic, and its retained copy under a former type name."""
    entries = [
        {
            "topic": f"Plant/WTP/{type_}/RawWater_01/{signal}",
            "last_value": 1.0,
            "stale": stale,
            "quality": "uncertain" if stale else "good",
        }
        for type_, stale in (("OldPump", True), ("Pump", False))
    ]
    return entries if old_first else entries[::-1]


@pytest.mark.parametrize("old_first", [True, False])
def test_a_leftover_topic_does_not_hide_the_live_one(states, old_first):
    signals = LiveSignals(multi_agent_loop._topology)
    signals.see({"entries": _renamed(old_first, "Flow")})
    assert signals.specialist_note("intake") == ""
    states(_renamed(old_first, "Running"))
    assert claude_loop.running_state_for(["RawWater_01"]) == "Running: RawWater_01"
