"""The local-model loop offers the same tools as the others (gh-143)."""

import asyncio
import contextlib

import control
import openai_loop


def test_a_local_model_is_offered_only_the_permitted_tools(monkeypatch):
    write = {"readOnlyHint": False, "destructiveHint": False}
    destructive = {"readOnlyHint": False, "destructiveHint": True}
    tools = [
        {"name": n, "description": "", "annotations": a}
        for n, a in (
            ("audit__list_incidents", {"readOnlyHint": True}),
            ("memory__append_specialist_memory", write),
            ("mqtt__write_tag", destructive),
        )
    ]
    offered = []

    async def listed():
        return tools

    class Client:
        def __init__(self, **kwargs):
            self.chat = self.completions = self

        async def create(self, **kwargs):
            offered.extend(t["function"]["name"] for t in kwargs["tools"])
            raise RuntimeError("stop here")

    monkeypatch.setattr(openai_loop, "list_mcp_tools", listed)
    monkeypatch.setattr(openai_loop, "AsyncOpenAI", Client)
    monkeypatch.setattr(openai_loop.audit, "log", lambda *a, **k: None)
    monkeypatch.setattr(openai_loop.metrics, "log_turn", lambda **k: None)

    async def run():
        with contextlib.suppress(StopAsyncIteration):
            async for _ in openai_loop.run_chat(
                [{"role": "user", "content": "hi"}], "m", base_url="http://x"
            ):
                pass

    asyncio.run(run())
    assert offered == [t["name"] for t in control.offered_to_models(tools)]
    assert offered == ["audit__list_incidents"]
