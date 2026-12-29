"""How much of a memory file reaches the prompt (gh-143)."""

import asyncio
import logging

import pytest
from fieldworks.memory import SpecialistMemory

import multi_agent_loop
from session_units import SessionUnits
from specialist_memory import MAX_CHARS, for_prompt


def _entry(n, text="note"):
    return f"\n## 2026-08-01 10:{n % 60:02d} UTC\n{text} {n}\n"


def test_a_short_file_goes_in_whole(caplog):
    memory = _entry(1) + _entry(2, "two\n\n## Not a header\nparagraphs")
    assert for_prompt(memory, "intake") == memory.strip()
    assert not caplog.records


@pytest.mark.parametrize("empty", ["", "\n \n"])
def test_an_empty_file_gives_nothing(empty):
    assert for_prompt(empty, "intake") == ""


def test_a_long_file_gives_the_newest_whole_entries(caplog):
    entries = [_entry(n, "x" * 400) for n in range(320)]
    shown = for_prompt("".join(entries), "intake")
    first, _, rest = shown.partition("\n\n")
    kept = rest.split("\n\n")
    assert len(rest) <= MAX_CHARS < len(rest) + len(entries[0])
    assert kept == [e.strip() for e in entries[-len(kept) :]]
    assert first == f"[{320 - len(kept)} older entries not shown]"
    [line] = [r.getMessage() for r in caplog.records]
    assert "intake" in line and str(320 - len(kept)) in line


def test_a_newest_entry_over_the_limit_is_cut_not_dropped():
    shown = for_prompt(_entry(1) + _entry(2, "y" * 50_000), "intake")
    assert "## 2026-08-01 10:02 UTC\nyyy" in shown and shown.endswith("[truncated]")
    assert len(shown) < MAX_CHARS + 100


def test_it_reads_what_core_writes(tmp_path):
    memory = SpecialistMemory(tmp_path)
    memory.append("intake", "first " + "a" * 9_000)
    memory.append("intake", "second " + "b" * 9_000)
    shown = for_prompt(memory.get("intake"), "intake")
    assert "second" in shown and "first" not in shown


@pytest.mark.parametrize(
    "reply, expected", [("## 2026-08-01 10:00 UTC\nBearing noise", True), ("", False)]
)
def test_the_specialists_prompt_carries_it(monkeypatch, reply, expected):
    systems = _run(monkeypatch, reply)
    assert ("Bearing noise" in systems[0]) is expected
    assert ("Accumulated knowledge" in systems[0]) is expected


def test_an_error_from_memory_mcp_never_reaches_the_prompt(monkeypatch):
    assert "refused" not in _run(monkeypatch, "Error calling tool: refused")[0]


def test_the_prompt_has_the_limit(monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    big = "".join(_entry(n, "x" * 400) for n in range(320))
    grown = len(_run(monkeypatch, big)[0]) - len(_run(monkeypatch, "")[0])
    assert 0 < grown < MAX_CHARS + 300


def _run(monkeypatch, reply):
    """The system prompts one specialist sends when its memory is `reply`."""
    systems = []

    async def call(tool, args):
        return reply if tool == "memory__get_specialist_memory" else "{}"

    class Messages:
        def stream(self, **kwargs):
            systems.append(str(kwargs["system"]))
            raise RuntimeError("stop here")

    class Client:
        class beta:
            messages = Messages()

    monkeypatch.setattr(multi_agent_loop, "call_mcp_tool", call)
    monkeypatch.setattr(multi_agent_loop.metrics, "log_turn", lambda **k: None)
    asyncio.run(
        multi_agent_loop._run_specialist(
            multi_agent_loop.SPECIALISTS[0],
            "How is it?",
            Client(),
            [],
            "s1",
            "m",
            asyncio.Queue(),
            SessionUnits(multi_agent_loop._topology),
        )
    )
    return systems
