"""Follow-up turns (gh-120): the operator's next question in a conversation
gets fieldworks-core's FOLLOW_UP_INSTRUCTION, and its session record carries a
status only when the answer gave one. The model and the tools are faked."""

import asyncio
import contextlib
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import claude_loop
import metrics
import multi_agent_loop
import session_store
import verdict

root = Path(__file__).parent.parent
sys.path.insert(0, str(root / "enterprise"))
sys.path.insert(0, str(root / "enterprise" / "orchestrator"))

import enterprise_loop  # noqa: E402

FIRST = [{"role": "user", "content": "Please diagnose RawWater_01"}]
FOLLOW_UP = [
    *FIRST,
    {"role": "assistant", "content": "Flow is low."},
    {"role": "user", "content": "is flow still dropping?"},
]
FINDINGS = (
    "FINDINGS:\nStatus: Fault Detected\nConfidence: 0.9\nKey observations:\n- Tripped"
)


class _Model:
    """Answers every call with `text`, keeping the system prompt of each."""

    def __init__(self, text):
        self.text = text
        self.systems = []
        self.beta = SimpleNamespace(messages=self)
        self.messages = self

    def stream(self, **kwargs):
        self.systems.append(kwargs["system"])
        return self._stream()

    @contextlib.asynccontextmanager
    async def _stream(self):
        async def events():
            yield SimpleNamespace(
                type="content_block_delta",
                delta=SimpleNamespace(type="text_delta", text=self.text),
            )

        async def final():
            return SimpleNamespace(
                stop_reason="end_turn",
                stop_details=None,
                content=[SimpleNamespace(type="text", text=self.text)],
                usage=SimpleNamespace(
                    input_tokens=1,
                    output_tokens=1,
                    cache_creation_input_tokens=0,
                    cache_read_input_tokens=0,
                ),
            )

        class Stream:
            def __aiter__(self):
                return events()

            get_final_message = staticmethod(final)

        yield Stream()


@pytest.fixture(autouse=True)
def _scratch(monkeypatch, tmp_path):
    monkeypatch.setattr(session_store, "_DB_PATH", str(tmp_path / "metrics.db"))
    session_store._init_db()
    monkeypatch.setattr(metrics, "log_turn", lambda **kw: None)

    async def nothing(*args, **kwargs):
        return ""

    async def no_tools(*args, **kwargs):
        return []

    for mod in (claude_loop, multi_agent_loop, enterprise_loop):
        monkeypatch.setattr(mod, "call_mcp_tool", nothing)
        monkeypatch.setattr(mod, "list_mcp_tools", no_tools)
    for mod in (claude_loop, multi_agent_loop):
        monkeypatch.setattr(mod, "_fetch_process_state", nothing)
    monkeypatch.setattr(claude_loop, "_fetch_fault_history", nothing)
    monkeypatch.setattr(enterprise_loop.audit, "log", lambda *a, **kw: None)


LOOPS = {
    "single": lambda m: claude_loop.run_chat(m, "claude-test", base_url="http://x"),
    "multi": lambda m: multi_agent_loop.run_multi_agent(m, "claude-test"),
    "enterprise": lambda m: enterprise_loop.run_chat(m),
}


def _run(monkeypatch, mode, messages, text="Flow is steady."):
    model = _Model(text)
    for mod in (claude_loop, multi_agent_loop, enterprise_loop):
        monkeypatch.setattr(mod.anthropic, "AsyncAnthropic", lambda **kw: model)

    async def body():
        return [json.loads(chunk) async for chunk in LOOPS[mode](messages)]

    events = asyncio.run(body())
    assert not [e for e in events if e["type"] == "error"], events
    return model


def _text(system) -> str:
    return system if isinstance(system, str) else "".join(b["text"] for b in system)


@pytest.mark.parametrize("mode", LOOPS)
def test_a_follow_up_ends_its_system_prompt_with_the_instruction(monkeypatch, mode):
    (system,) = _run(monkeypatch, mode, FOLLOW_UP).systems
    assert verdict.FOLLOW_UP_INSTRUCTION in _text(system)


def test_only_cascade_is_told_how_to_read_the_plant(monkeypatch):
    """The other loops' prompts already cover it (gh-125)."""
    told = {
        mode: "Reading the plant on this turn"
        in _text(_run(monkeypatch, mode, FOLLOW_UP).systems[0])
        for mode in LOOPS
    }
    assert told == {"single": False, "multi": True, "enterprise": False}


@pytest.mark.parametrize("mode", LOOPS)
def test_a_first_turn_never_gets_it(monkeypatch, mode):
    # multi: every fanned-out specialist, and Cascade's synthesis.
    systems = _run(monkeypatch, mode, FIRST, FINDINGS).systems
    assert len(systems) == (
        len(multi_agent_loop.SPECIALISTS) + 1 if mode == "multi" else 1
    )
    assert not [s for s in systems if verdict.FOLLOW_UP_INSTRUCTION in _text(s)]


@pytest.mark.parametrize("mode", ["single", "multi"])
def test_the_cached_block_is_the_same_on_both(monkeypatch, mode):
    first = _run(monkeypatch, mode, FIRST, FINDINGS).systems[-1]
    later = _run(monkeypatch, mode, FOLLOW_UP).systems[-1]
    assert later[0] == first[0]
    assert "cache_control" in later[0]
    # Cascade's follow-up block is long and never changes, so it is cached too.
    assert ("cache_control" in later[1]) == (mode == "multi")


def test_a_follow_ups_verdict_is_recorded(monkeypatch):
    # Multi-agent also needs a live reading: test_follow_up_readings.py.
    _run(monkeypatch, "single", FOLLOW_UP, f"It tripped.\n\n{FINDINGS}")
    (row,) = session_store.get_session_summaries()
    assert (row["status"], row["confidence"]) == ("Fault Detected", 0.9)


@pytest.mark.parametrize("mode", ["single", "multi"])
def test_a_follow_up_without_a_verdict_records_none(monkeypatch, mode):
    # The keyword fallback would call this a fault; "Normal" would be a guess.
    _run(monkeypatch, mode, FOLLOW_UP, "Steady, with no sign of a fault.")
    (row,) = session_store.get_session_summaries()
    assert (row["status"], row["confidence"]) == (None, None)
    assert row["diagnosis"] == "Steady, with no sign of a fault."


def test_a_first_turn_keeps_the_keyword_fallback(monkeypatch):
    _run(monkeypatch, "single", FIRST, "Pump shows cavitation.")
    (row,) = session_store.get_session_summaries()
    assert row["status"] == "Fault Detected"


def test_incidents_leave_out_a_turn_without_a_verdict(tmp_path):
    """audit-mcp's list_incidents filter, on the rows above: a failed
    diagnosis ("Unknown") is an incident, a plain answer isn't."""
    source = (root / "audit-mcp" / "server.py").read_text()
    condition = "status NOT LIKE '%Normal%'"
    assert source.count(condition) == 2
    for sid, status in [("a", None), ("b", "Unknown"), ("c", "Fault Detected")]:
        session_store.log_session_summary(
            session_id=sid,
            user_question="q",
            equipment=[],
            diagnosis="d",
            status=status,
            confidence=None,
        )
    with contextlib.closing(sqlite3.connect(session_store._DB_PATH)) as c:
        rows = c.execute(
            f"SELECT session_id FROM session_summaries WHERE {condition}"  # nosec B608
        ).fetchall()
    assert sorted(r[0] for r in rows) == ["b", "c"]


def test_is_follow_up():
    assert verdict.is_follow_up(FOLLOW_UP)
    assert not verdict.is_follow_up(FIRST)
    assert not verdict.is_follow_up([])
