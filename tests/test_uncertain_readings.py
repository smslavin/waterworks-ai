"""Old readings are never shown to an agent as current (gh-128).

A broker keeps the last message on a topic for as long as it runs, so a dead
sensor still has a value. mqtt__scan marks that copy "retain": true, and since
mqtt-mcp 1.0.8 also "quality": "uncertain"."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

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


# ── the note beside a specialist's readings ──────────────────────────────────


def _signals(unit, live=(), old=()):
    return [
        {
            "topic": f"Plant/WTP/Pump/{unit}/{name}",
            "last_value": 1.0,
            "retain": name in old,
            "quality": "uncertain" if name in old else "good",
        }
        for name in (*live, *old)
    ]


def _note(*entries, units=("RawWater_01", "RawWater_02")):
    readings = multi_agent_loop._OldReadings(list(units))
    readings.see("mqtt__scan", json.dumps({"entries": list(entries)}))
    return readings.note(list(units))


def test_no_note_when_everything_is_live():
    assert _note(*_signals("RawWater_01", live=("Flow", "Running"))) == ""


def test_the_note_names_a_unit_with_no_live_reading():
    note = _note(
        *_signals("RawWater_01", old=("Flow", "Running")),
        *_signals("RawWater_02", live=("Flow",)),
    )
    assert "RawWater_01: no live reading at all" in note
    assert "Status: Anomaly Detected, Confidence: 0.3" in note
    assert "RawWater_02" not in note


def test_the_note_names_the_old_signals_of_a_live_unit():
    note = _note(*_signals("RawWater_01", live=("Flow",), old=("Pressure",)))
    assert "RawWater_01: no live reading of Pressure." in note
    assert "at all" not in note


def test_the_note_ignores_other_areas_units():
    assert _note(*_signals("UV_01", old=("Intensity",))) == ""


@pytest.mark.parametrize("order", [("old", "live"), ("live", "old")])
def test_a_signal_seen_live_once_is_live(order):
    # Specialists choose how long a scan lasts: a short one can miss a publish.
    readings = multi_agent_loop._OldReadings(["RawWater_01"])
    for state in order:
        entries = _signals("RawWater_01", **{state: ("Flow",)})
        readings.see("mqtt__scan", json.dumps({"entries": entries}))
    assert readings.note(["RawWater_01"]) == ""
    assert readings.synthesis_note() == ""


@pytest.mark.parametrize("result", ["Error calling mqtt__scan: down", "[]", "{}"])
def test_an_unreadable_scan_leaves_no_note(result):
    readings = multi_agent_loop._OldReadings(["RawWater_01"])
    readings.see("mqtt__scan", result)
    assert readings.note(["RawWater_01"]) == ""
    assert readings.synthesis_note() == ""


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
    intake = next(s for s in multi_agent_loop.SPECIALISTS if s["name"] == "intake")
    asyncio.run(
        multi_agent_loop._run_specialist(
            intake, "diagnose", model, [], "s", "m", queue, []
        )
    )
    _, second, fallback = model.asked
    result, note = second[-1]["content"]
    assert result["content"] == scan  # the reading itself is untouched
    assert note["type"] == "text" and "RawWater_01: no live reading" in note["text"]
    assert "RawWater_01: no live reading" in fallback[0]["content"]


def _synthesis_note(*entries):
    readings = multi_agent_loop._OldReadings(["RawWater_01", "RawWater_02"])
    readings.see("mqtt__scan", json.dumps({"entries": list(entries)}))
    return readings.synthesis_note()


def test_cascade_is_told_which_units_have_no_live_reading():
    note = _synthesis_note(
        *_signals("RawWater_01", old=("Flow", "Running")),
        *_signals("RawWater_02", live=("Flow",), old=("Pressure",)),
    )
    assert "no live reading at all from RawWater_01," in note
    assert "RawWater_02" not in note


def _multi_agent_run(monkeypatch, retained, cascade_says):
    """A real run with stub agents. Returns Cascade's input and the saved status."""
    seen = {}

    async def specialist(config, *args, old_readings, **kwargs):
        queue = args[5]
        entries = _signals("RawWater_01", **{"old" if retained else "live": ("Flow",)})
        old_readings.see("mqtt__scan", json.dumps({"entries": entries}))
        status = "Fault Detected" if config["name"] == "historian" else "Normal"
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


# ── leftovers from an old topic layout ───────────────────────────────────────


def _renamed(old_first, signal):
    """A unit's live topic, and its retained copy under a former type name."""
    entries = [
        {
            "topic": f"Plant/WTP/{type_}/RawWater_01/{signal}",
            "last_value": 1.0,
            "retain": retain,
            "quality": "uncertain" if retain else "good",
        }
        for type_, retain in (("OldPump", True), ("Pump", False))
    ]
    return entries if old_first else entries[::-1]


@pytest.mark.parametrize("old_first", [True, False])
def test_a_leftover_topic_does_not_hide_the_live_one(states, old_first):
    assert _note(*_renamed(old_first, "Flow")) == ""
    assert _synthesis_note(*_renamed(old_first, "Flow")) == ""
    states(_renamed(old_first, "Running"))
    assert claude_loop.running_state_for(["RawWater_01"]) == "Running: RawWater_01"
