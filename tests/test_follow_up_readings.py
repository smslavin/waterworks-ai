"""A multi-agent follow-up reads the plant itself (gh-125).

Cascade gets two reading tools on those turns, and a verdict counts only when
a scan on that turn returned a value the plant had just published. The model
plays a script; the aggregator is faked. verdict.annotate() is real, so these
see the events the panel sees."""

import asyncio
import contextlib
import json
from types import SimpleNamespace

import pytest

import control
import metrics
import multi_agent_loop
import session_store
import verdict

SCAN = "mqtt__scan"
QUERY = "influxdb__query"
PROPOSE = "control__propose_action"
CLEAR = "control__clear_fault"
UNIT = {"topic_pattern": "Plant/WTP/Pump/RawWater_01/#"}
FAULT = (
    "Flow has collapsed.\n\nFINDINGS:\nStatus: Fault Detected\nConfidence: 0.9\n"
    "Key observations:\n- Flow 1.75 L/min"
)
FIRST = [{"role": "user", "content": "Please diagnose RawWater_01"}]
FOLLOW_UP = [
    *FIRST,
    {"role": "assistant", "content": "Flow is low."},
    {"role": "user", "content": "is flow still dropping?"},
]

_READ = {"readOnlyHint": True}
_WRITE = {"readOnlyHint": False, "destructiveHint": True}
_TOOLS = [
    {"name": n, "description": "", "inputSchema": {"type": "object"}, "annotations": a}
    for n, a in [
        (PROPOSE, _READ),
        (CLEAR, _WRITE),
        ("audit__list_incidents", _READ),
        (SCAN, _READ),
        ("mqtt__read_tag", _READ),
        ("mqtt__get_topic_tree", _READ),
        ("mqtt__write_tag", _WRITE),
        (QUERY, _READ),
        ("influxdb__query_series", _READ),
        ("influxdb__write_point", _WRITE),
        ("memory__query_graph", _READ),
    ]
]


def _scan(*stale, topic="Plant/WTP/Pump/RawWater_01/Flow"):
    return json.dumps(
        {"entries": [{"topic": topic, "last_value": 1.75, "stale": r} for r in stale]}
    )


LIVE = _scan(False)


class _Plant:
    """The aggregator: answers a scan with `scan` and records every call."""

    def __init__(self, scan):
        self.scan = scan
        self.calls = []

    async def call(self, name, args, *_):
        self.calls.append(name)
        return self.scan if name == SCAN else "ok"

    async def tools(self, *_):
        return _TOOLS


class _Model:
    """Each turn is a string (the final answer) or a list of (tool, args)."""

    def __init__(self, turns):
        self.turns = iter(turns)
        self.requests = []
        self.beta = SimpleNamespace(messages=self)

    @contextlib.asynccontextmanager
    async def stream(self, **kwargs):
        self.requests.append(kwargs)
        turn = next(self.turns)
        text = turn if isinstance(turn, str) else ""
        content = [
            SimpleNamespace(type="tool_use", id=f"t{i}", name=n, input=a)
            for i, (n, a) in enumerate([] if text else turn)
        ]

        async def events():
            if text:
                yield SimpleNamespace(
                    type="content_block_delta",
                    delta=SimpleNamespace(type="text_delta", text=text),
                )

        async def final():
            return SimpleNamespace(
                stop_reason="end_turn" if text else "tool_use",
                stop_details=None,
                content=content or [SimpleNamespace(type="text", text=text)],
                usage=SimpleNamespace(
                    input_tokens=1,
                    output_tokens=1,
                    cache_creation_input_tokens=0,
                    cache_read_input_tokens=0,
                ),
            )

        class Stream:
            get_final_message = staticmethod(final)

            def __aiter__(self):
                return events()

        yield Stream()


@pytest.fixture(autouse=True)
def _scratch(monkeypatch, tmp_path):
    monkeypatch.setattr(session_store, "_DB_PATH", str(tmp_path / "metrics.db"))
    session_store._init_db()
    monkeypatch.setattr(metrics, "log_turn", lambda **kw: None)
    monkeypatch.setattr(multi_agent_loop.audit, "log", lambda *a, **kw: None)
    monkeypatch.setattr(
        multi_agent_loop.model_params, "assistant_turn", lambda content: content
    )
    for state in (control._pending, control._proposals, control._grants):
        state.clear()


def _run(monkeypatch, turns, messages=FOLLOW_UP, scan=LIVE, state_fetches=None):
    """One chat turn; any proposal is approved. Returns (events, model, plant)."""
    model, plant = _Model(turns), _Plant(scan)
    monkeypatch.setattr(
        multi_agent_loop.anthropic, "AsyncAnthropic", lambda **kw: model
    )
    monkeypatch.setattr(multi_agent_loop, "call_mcp_tool", plant.call)
    monkeypatch.setattr(multi_agent_loop, "list_mcp_tools", plant.tools)

    async def fetch_state():
        if state_fetches is not None:
            state_fetches.append(1)

    async def no_specialist(*args, **kwargs):
        await args[6].put(None)

    monkeypatch.setattr(multi_agent_loop, "_fetch_process_state", fetch_state)
    monkeypatch.setattr(multi_agent_loop, "_run_specialist", no_specialist)

    async def body():
        events = []
        stream = verdict.annotate(
            multi_agent_loop.run_multi_agent(messages, "claude-test")
        )
        async for chunk in stream:
            events.append(json.loads(chunk))
            if events[-1]["type"] == "action_proposed":
                action_id = events[-1]["action_id"]
                asyncio.get_running_loop().call_later(
                    0.01, control.resolve, action_id, "approved"
                )
        return events

    events = asyncio.run(body())
    assert not [e for e in events if e["type"] == "error"], events
    return events, model, plant


def _verdicts(events):
    return [e["status"] for e in events if e["type"] == "verdict"]


def _recorded():
    (row,) = session_store.get_session_summaries()
    return row["status"], row["confidence"]


# ── what Cascade is offered ────────────────────────────────────────────────


def _offered(model):
    return {t["name"] for t in model.requests[-1]["tools"]}


def test_a_follow_up_adds_exactly_two_reading_tools(monkeypatch):
    _, first, _ = _run(monkeypatch, ["Fine."], FIRST)
    _, later, _ = _run(monkeypatch, ["Fine."])
    assert _offered(first) == {PROPOSE, CLEAR, "audit__list_incidents"}
    assert _offered(later) - _offered(first) == {SCAN, QUERY}


def test_a_follow_up_does_not_wait_for_the_specialists_running_state(monkeypatch):
    fetches = []
    _run(monkeypatch, ["Fine."], state_fetches=fetches)
    assert fetches == []
    _run(monkeypatch, ["Fine."], FIRST, state_fetches=fetches)
    assert fetches == [1]


def test_cascade_knows_what_normal_looks_like(monkeypatch):
    """Without ranges it saw a running pump at zero flow in gh-125's live check
    and left the status alone."""
    _, model, _ = _run(monkeypatch, ["Fine."])
    prompt = model.requests[-1]["system"][1]["text"]
    topology = multi_agent_loop._topology
    for unit in topology.equipment_instances:
        assert unit.name in prompt
    assert "Flow: normal 200–450 L/min" in prompt
    assert "Running: normally true" in prompt
    assert topology.equipment_types[0].fault_modes[0].description in prompt


# ── a verdict needs a live reading ─────────────────────────────────────────


def test_a_verdict_after_a_live_scan_counts(monkeypatch):
    events, _, _ = _run(monkeypatch, [[(SCAN, UNIT)], FAULT])
    assert _verdicts(events) == ["Fault Detected"]
    assert _recorded() == ("Fault Detected", 0.9)
    (row,) = session_store.get_session_summaries()
    assert row["equipment"] == "raw_water_pump_1"
    assert row["affected_units"] is None  # FAULT has no Affected units line


@pytest.mark.parametrize(
    "scan, affected", [(LIVE, "raw_water_pump_1,uv_1"), (_scan(True), None)]
)
def test_only_a_verdict_that_counts_records_affected_units(monkeypatch, scan, affected):
    named = FAULT.replace("Key obs", "Affected units: UV_01, RawWater_01\nKey obs")
    _run(monkeypatch, [[(SCAN, UNIT)], named], scan=scan)
    (row,) = session_store.get_session_summaries()
    assert row["affected_units"] == affected


@pytest.mark.parametrize(
    "scan",
    [
        "Error calling mqtt__scan: not connected",
        _scan(),
        _scan(True, True),
        # The simulator's fault notice isn't a reading.
        _scan(False, topic="Plant/WTP/Events/FaultInjected"),
        '["unexpected"]',
    ],
    ids=["failed", "empty", "all stale", "event only", "other shape"],
)
def test_a_verdict_without_live_values_does_not(monkeypatch, scan):
    events, _, _ = _run(monkeypatch, [[(SCAN, UNIT)], FAULT], scan=scan)
    assert _verdicts(events) == []
    assert _recorded() == (None, None)


@pytest.mark.parametrize("tool", ["audit__list_incidents", QUERY])
def test_past_records_are_not_a_live_reading(monkeypatch, tool):
    """gh-120's live run: a status lowered mid-fault from an old audit record."""
    events, _, _ = _run(monkeypatch, [[(tool, {})], FAULT])
    assert _verdicts(events) == []
    assert _recorded() == (None, None)


def test_a_first_turn_needs_no_scan_by_cascade(monkeypatch):
    events, _, _ = _run(monkeypatch, [FAULT], FIRST)
    assert _verdicts(events) == ["Fault Detected"]


def test_the_hold_never_reaches_the_client(monkeypatch):
    events, _, _ = _run(monkeypatch, [[(SCAN, UNIT)], "Steady."])
    assert not [e for e in events if e["type"].startswith("verdict")]


# ── the cap on reading calls ───────────────────────────────────────────────


def test_reading_is_capped_but_an_approval_still_completes(monkeypatch):
    limit = multi_agent_loop.FOLLOW_UP_MAX_READS
    args = {"target": "RawWater_01"}
    proposal = {"action_type": "fault_clear", "description": "Clear it", **args}
    events, _, plant = _run(
        monkeypatch,
        [
            *[[(SCAN, UNIT)]] * limit,
            [(SCAN, UNIT), (QUERY, {})],
            [(PROPOSE, proposal)],
            [(CLEAR, args)],
            "Cleared.",
        ],
    )
    assert plant.calls == [SCAN] * limit + [CLEAR]
    results = [e["result"] for e in events if e["type"] == "tool_result"]
    assert [r.startswith("Error") for r in results[limit : limit + 2]] == [True, True]
