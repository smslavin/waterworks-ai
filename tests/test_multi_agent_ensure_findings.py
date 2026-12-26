"""multi_agent_loop._ensure_findings on fieldworks-core 1.8.0 (gh-117).

A FINDINGS block whose status isn't one of the three values is no longer a
verdict (fieldworks-core#53), so the cheap follow-up call now covers it as
well as a missing block. The model client is faked: no network, no API key.
"""

import asyncio
from types import SimpleNamespace

import multi_agent_loop


class _FakeMessages:
    def __init__(self, reply: str):
        self.reply = reply
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        self.asked = kwargs["messages"][0]["content"]
        return SimpleNamespace(content=[SimpleNamespace(text=self.reply)])


def _client(reply: str):
    return SimpleNamespace(messages=_FakeMessages(reply))


ANALYSIS = "Flow is 258 L/min and power 43 kW, both in band.\n\n"
VALID = (
    "FINDINGS:\nStatus: Normal\nConfidence: 0.8\nKey observations:\n- Flow in band\n"
)
FREE_TEXT = (
    "FINDINGS:\nStatus: Mostly fine after the earlier episode\n"
    "Confidence: 0.8\nKey observations:\n- Flow in band\n"
)


def _ensure(client, text):
    return asyncio.run(multi_agent_loop._ensure_findings(client, "m", text, "intake"))


def test_a_valid_block_makes_no_follow_up_call():
    client = _client(" Normal\nConfidence: 0.9\n")
    assert _ensure(client, ANALYSIS + VALID) == ANALYSIS + VALID
    assert client.messages.calls == 0


def test_a_free_text_status_gets_the_follow_up_block():
    client = _client(" Normal\nConfidence: 0.7\nKey observations:\n- Flow in band\n")
    text = _ensure(client, ANALYSIS + FREE_TEXT)
    assert client.messages.calls == 1
    assert multi_agent_loop._parse_findings(text) == ("Normal", 0.7)


def test_a_free_text_follow_up_leaves_the_specialist_unknown():
    client = _client(" Probably fine\nConfidence: 0.7\n")
    text = _ensure(client, ANALYSIS + FREE_TEXT)
    assert client.messages.calls == 1
    assert multi_agent_loop._parse_findings(text) == ("Unknown", 0.0)


def test_the_follow_up_asks_for_the_whole_block():
    client = _client(" Normal\nConfidence: 0.7\n")
    _ensure(client, ANALYSIS)
    assert multi_agent_loop.verdict.FINDINGS_BLOCK in client.messages.asked
    assert "Affected units" in client.messages.asked
