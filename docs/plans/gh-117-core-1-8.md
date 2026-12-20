# Plan: Move to fieldworks-core 1.8.0

Issue: #117 · Status: done · Accepted: 2026-12-20

## Intent
fieldworks-core 1.8.0 (PyPI, 2026-12-20) fixes the verdict parser bugs behind #112 and session 217:
- a streamed block closes only on complete lines;
- `status` is always one of the three values, with any qualifier in `status_note`;
- a block with any other status is not a verdict;
- points are top-level bullets only;
- the FINDINGS and SUMMARY instructions ask for a short closing block.

This repo should require 1.8.0 where it parses or prompts for verdicts, get the new instructions into every prompt that asks for a block, and keep showing the qualifier the card used to show inside the status.

## What reading the code found
- **The services that use the verdict:**
  - `chat-ui` parses it and builds the prompts. It pins `>=1.6.0`, and its lock and venv are on 1.6.0.
  - `enterprise/orchestrator` builds the SUMMARY prompt through `build_enterprise_system`.
  - `enterprise/diagnose_plant_mcp` formats each plant's verdict with `format_plant_summary`, which shows `status_note` from 1.8.0 on.
  - `enterprise/query_history_mcp` uses core but not the verdict.

  The three enterprise services pin `>=1.5.0`, and their locks and venvs are on 1.5.0. Each service declares core in `requirements.txt` and `pyproject.toml` and locks it in `uv.lock`. CI installs from `requirements.txt`.
- **Single-agent mode doesn't get core's instructions.** `claude_loop.build_system_prompt` embeds the bare `verdict.FINDINGS_BLOCK` and `SUMMARY_BLOCK` templates in this repo's own wording. 1.8.0's guidance (bare status, 3–5 one-line bullets, analysis outside the block) is in `FINDINGS_INSTRUCTION`/`SUMMARY_INSTRUCTION`, so it never reaches single-agent mode. That's the mode that produced session 217. Specialists, the Historian and Cascade already get the instructions from core.
- **`_ensure_findings` needs no change.** With 1.8.0, a free-text status makes `parse()` return None. The follow-up call then appends a block whose `Status:` is prefilled, and the parser takes that last block. If the follow-up also gives free text, the specialist is "Unknown" (`_parse_findings`). Nothing tests it today.
- **`session_store.extract_status_single`**: a qualified status now resolves to one of the three, and anything else falls back to the keyword heuristic. No change.
- **The card loses text without a change.** Before 1.8.0 the card's status line showed "NORMAL (RECOVERED FROM AN EARLIER FAULT EPISODE)". From 1.8.0 that qualifier is in `status_note`, which the frontend doesn't read.
- **The ui-check fixtures** (`scripts/ui-fixtures/*.sse`) were recorded with 1.7.0. Regenerated with 1.8.0, the whole-answer fixture should show 2 points and a note, not 17 points.
- **The template drift check** in CI fetches core's `examples/` at the installed version. `examples/` is unchanged between v1.7.0 and v1.8.0.

## Files that change
- **Pins:** `chat-ui/{requirements.txt,pyproject.toml,uv.lock}` go to `fieldworks-core[memory,trust]>=1.8.0`. The same three files in `enterprise/orchestrator`, `enterprise/diagnose_plant_mcp` and `enterprise/query_history_mcp` go to `fieldworks-core>=1.8.0`. Lock with `uv lock --upgrade-package fieldworks-core` in each, so nothing else moves. `query_history_mcp` doesn't use the verdict, but the issue lists it, and keeping the enterprise layer on one core version is simpler to reason about.
- **`chat-ui/claude_loop.py`:** the "Diagnostic output format" section embeds `verdict.FINDINGS_INSTRUCTION` (for a single piece of equipment) and `verdict.SUMMARY_INSTRUCTION` (for an area or plant overview), in place of the bare blocks and the hand-written paragraphs those instructions now cover. The sentence "Omit both blocks for general conversation…" stays. `build_system_prompt` passes the instructions instead of the blocks.
- **`chat-ui/frontend/src/stores/chat.ts`:** `Verdict` gains `status_note: string | null`.
- **The cards** (`NodePanel.vue`, `AreaPanel.vue`, `PlantPanel.vue`, `PanelHistory.vue`): when there's a note, a muted line under the status row reads "recovered from an earlier fault episode". This answers the issue's open question; see Rejected alternatives.
- **`tests/test_multi_agent_ensure_findings.py`** (new):
  - a free-text status triggers the follow-up and ends with a parseable block;
  - a valid block makes no call;
  - a follow-up that's still free text leaves the specialist "Unknown".
- **`tests/test_claude_loop_prompt.py`** (new): the single-agent prompt carries both instructions, each block exactly once, and the "Omit both blocks" sentence.
- **`chat-ui/frontend/src/tests/components/PanelTranscript.test.ts`:** a card shows the note when there is one and no extra line when there isn't, on both a live card and an earlier turn's card.
- **`scripts/ui-fixtures/fixtures/*.sse`:** regenerated with `make_fixtures.py` on 1.8.0.
- **`chat-ui/static/`:** rebuilt.

## Other repos
- **fieldworks-core:** done (1.8.0, fieldworks-core#55).
- **fieldworks-spec:** #26 merged. The v0.6 release PR is waiting on this issue's release, so its Compatibility row can name waterworks-ai 3.7.0.

## Order of work
1. **Pins and locks** in the four services. Reinstall each venv (`uv sync`), plus the root `.venv` (`scripts/verify.sh --setup`, or `uv pip install -r chat-ui/requirements.txt` into it). Run `scripts/verify.sh`: the whole suite on 1.8.0.
2. **The `_ensure_findings` tests.** They pass on 1.8.0 without code changes; they're here to pin down the behavior.
3. **`claude_loop.py`'s prompt and its test.**
4. **`status_note` on the cards and its tests.** Rebuild `chat-ui/static`.
5. **Regenerate the fixtures.** Restart chat-ui on its 1.8.0 venv.
6. **Browser check** (CLAUDE.md, Testing), all against the running stack:
   - `ui-check.mjs` with `whole-answer-in-block` and a follow-up: 2 points and the note on the live card and on the earlier turn.
   - `ui-check.mjs` with `well-formed` and two follow-ups: unchanged.
   - One `--live` single-agent node diagnosis: the reply puts its analysis before a short FINDINGS block, and the card shows no more than 5 points. This is one real model call.
7. `scripts/verify.sh --all`, then review against REVIEW.md.

## Risks
- **The prompt change alters single-agent replies.** That's the point, but it's the change most likely to surprise. The live check in step 6 shows one real reply. The SUMMARY instruction keeps "lead with the conclusion", and the FINDINGS instruction keeps "end with the block", so the shape stays the same.
- **Prompt caching:** a one-time miss on the single-agent system prompt after the upgrade.
- **Local venvs only change when reinstalled.** A pin in `requirements.txt` does nothing to an existing venv. The release notes' upgrade steps say to run `uv sync` in chat-ui and the enterprise services, as v3.6.0's did, including in a second plant's checkout.
- **`uv lock --upgrade-package`** could still move a transitive dependency if 1.8.0 changed its requirements. It didn't (its base dependencies are pydantic and pyyaml, and the extras are unchanged), and the lock diff will show anything that moved.
- **More follow-up calls:** a free-text status now costs one extra Haiku call per specialist. With the new instructions that should be rare. The tests pin the behavior, and the call is capped at 256 tokens.

## Rejected alternatives
- **Leave `status_note` off the card:** the qualifier was visible before (inside the status), so dropping it would lose information the operator had.
- **Show the note inside the status line** ("NORMAL · recovered…"): the status line is a colored, uppercase label, and a long note in it is what made session 217's header wrap over two lines. A muted line under it keeps the status readable.
- **Add the 1.8.0 rules to `claude_loop.py` in this repo's own wording:** that duplicates core's guidance and drifts the next time core changes it. CLAUDE.md says prompts come from core.
- **Bump every service to 1.8.0:** the others don't use the agent contracts, and a bump there only churns lockfiles for no behavior change.

## Proof
- **The new tests pass:** `tests/test_multi_agent_ensure_findings.py` and `tests/test_claude_loop_prompt.py` in pytest, and the new `PanelTranscript.test.ts` cases in vitest.
- **1.8.0 is what actually runs:** `chat-ui` and the three enterprise venvs report `fieldworks-core` 1.8.0, and so does each `uv.lock`.
- **Browser screenshots:** the whole-answer fixture shows 2 points and the note, and the live single-agent reply has a short FINDINGS block.
- **`scripts/verify.sh --all`** ends with `VERIFY OK`.

## Changes during build
- **`chat-ui/verdict.py`** also re-exports `SUMMARY_INSTRUCTION`; it re-exported `FINDINGS_INSTRUCTION` only, and `claude_loop` reaches core's names through it.
- **`Verdict.status_note` is optional** in `stores/chat.ts` (`status_note?: string | null`), not required. The enterprise region proxy forwards other plants' verdict events as they are, and a plant still on an older core sends none.
- **The whole-answer fixture shows 6 points, not 2.** The plan miscounted: the fixture's block has 6 top-level bullets. Six is at the display cap, so all six show. The well-formed fixture now records a single complete verdict instead of an early 0-point one followed by the full one, which is the #52 fix in action.
- **Browser check against the running stack, with chat-ui restarted on 1.8.0:**
  - whole-answer plus a follow-up: "Normal" with "recovered from an earlier fault episode" under it, 6 points, and the note kept on the earlier turn's card;
  - well-formed plus two follow-ups: unchanged;
  - one `--live` single-agent diagnosis of RawWater_01: about 2,250 characters of analysis, then a FINDINGS block with a bare status and 5 one-line bullets, sent as a single verdict event.
- **Not in the plan: CLAUDE.md.** A one-off preview script imported `claude_loop` (and so `audit`) without `AUDIT_LOG_PATH`. It wrote one plaintext `audit_log_opened` record (seq 1, 2026-12-20T20:44:02Z) to the real `chat-ui/audit.jsonl`, breaking the hash chain at that line. The record was left in place: an audit log isn't edited. It's the second time this class has bitten (after gh-106's tests), so CLAUDE.md's smoke-testing section now says to set `AUDIT_LOG_PATH` for any script that imports chat-ui modules.
- **`scripts/verify.sh --all`:** 486 pytest, 254 vitest, `VERIFY OK`.
