"""The single-agent system prompt asks for verdict blocks with fieldworks-core's
instructions, not just the bare templates (gh-117): 1.8.0's guidance (a bare
status, 3-5 one-line bullets, the analysis outside the block) lives in the
instructions, and single-agent mode is where a model put its whole answer
inside FINDINGS (session 217)."""

import claude_loop
import verdict


def _prompt() -> str:
    return claude_loop.build_system_prompt("Process units: none", "")


def test_prompt_carries_both_instructions():
    prompt = _prompt()
    assert verdict.FINDINGS_INSTRUCTION in prompt
    assert verdict.SUMMARY_INSTRUCTION in prompt


def test_each_block_appears_once():
    prompt = _prompt()
    assert prompt.count("FINDINGS:\nStatus:") == 1
    assert prompt.count("SUMMARY:\nStatus:") == 1


def test_follow_ups_still_omit_both_blocks():
    assert "Omit both blocks for general conversation" in _prompt()
