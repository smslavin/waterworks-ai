"""gh-157: chat-ui usually starts before memory-mcp is ready. The severities it
couldn't read then must load later, and until they do the operator can see it."""

import asyncio
import json

import pytest

import backend
import monitor

# What call_mcp_tool returns while the aggregator has no memory-mcp tools yet.
NOT_READY = "Error: Unknown tool: memory__get_severity_for_attribute"


class _IdleMonitor:
    def __init__(self, **_):
        pass

    async def start(self):
        pass


class _Memory:
    """memory-mcp behind the aggregator. Not ready for the first lookups."""

    def __init__(self, failures, answer="critical"):
        self.failures = failures
        self.answer = answer
        self.asked = []

    async def call(self, name, args, url):
        assert name == "memory__get_severity_for_attribute"
        self.asked.append((args["type_id"], args["attr_id"], args["condition"]))
        if len(self.asked) <= self.failures:
            return NOT_READY
        return json.dumps(self.answer)


LOOKUPS = {
    (m["type_id"], m["attr_id"], c)
    for m in monitor._NORMAL_MAP.values()
    for c in ("below_min", "above_max")
}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for key, meta in monitor._NORMAL_MAP.items():
        monkeypatch.setitem(monitor._NORMAL_MAP, key, dict(meta))
        monitor._NORMAL_MAP[key]["severity_below"] = monitor._DEFAULT_SEVERITY
        monitor._NORMAL_MAP[key]["severity_above"] = monitor._DEFAULT_SEVERITY
    monkeypatch.setattr(backend, "_monitor", None)
    monkeypatch.setattr(monitor, "AnomalyMonitor", _IdleMonitor)
    monkeypatch.setattr(monitor, "SEVERITY_RETRY_SECONDS", 0.01, raising=False)
    backend._bg_tasks.clear()


def _severities():
    return {
        m[side]
        for m in monitor._NORMAL_MAP.values()
        for side in ("severity_below", "severity_above")
    }


async def _health():
    return json.loads((await backend.health_endpoint(None)).body)


def _start(monkeypatch, memory, until=lambda: False, seconds=1.0):
    """Start the monitor as chat-ui does, and wait until it is as expected.
    Returns /api/health from then."""
    monkeypatch.setattr(monitor, "call_mcp_tool", memory.call)

    async def body():
        await backend._ensure_monitor_started()
        end = asyncio.get_running_loop().time() + seconds
        while not until() and asyncio.get_running_loop().time() < end:
            await asyncio.sleep(0.01)
        health = await _health()
        for task in list(backend._bg_tasks):
            task.cancel()
        return health

    return asyncio.run(body())


def test_severities_load_once_memory_mcp_is_up(monkeypatch):
    memory = _Memory(failures=2 * len(LOOKUPS))
    health = _start(monkeypatch, memory, lambda: _severities() == {"critical"})
    assert _severities() == {"critical"}
    assert health["alarm_severities"] == "ok"


def test_only_failed_lookups_are_asked_again(monkeypatch):
    memory = _Memory(failures=3)
    _start(monkeypatch, memory, lambda: _severities() == {"critical"})
    assert _severities() == {"critical"}
    assert len(memory.asked) == len(LOOKUPS) + 3


def test_an_attribute_without_a_severity_is_not_asked_again(monkeypatch):
    memory = _Memory(failures=0, answer=None)
    health = _start(monkeypatch, memory, seconds=0.2)
    assert sorted(memory.asked) == sorted(LOOKUPS)
    assert _severities() == {monitor._DEFAULT_SEVERITY}
    assert health["alarm_severities"] == "ok"


def test_health_shows_that_severities_are_missing(monkeypatch):
    memory = _Memory(failures=10**9)
    health = _start(monkeypatch, memory, seconds=0.1)
    assert health["alarm_severities"] == "error"
