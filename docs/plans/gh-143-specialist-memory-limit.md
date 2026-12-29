# Plan: Keep specialist memory to what operators saved

Issue: #143 · Status: done · Accepted: 2026-12-29

## Intent
A specialist's memory file should hold what an operator chose to keep, and take a limited part of the
prompt. Today every confident finding adds an entry, and the whole file goes in front of the prompt.

## What reading the code found
- **Two paths write without an operator.** `_run_specialist()` appends after each confident finding.
  In single-agent mode the model is also offered `memory__append_specialist_memory`, because it is
  annotated as a non-destructive write.
- **All stored entries are automatic**, on both plants: 1,080 here and 379 at Eastside. Each starts
  with `Session <8 hex digits>: `. The longest is 655 characters.
- **Nothing depends on the entries.** The same finding is an incident on each affected unit, which the
  Historian reads. No operator insight has gone to these files yet.

## Decisions
1. **Automatic entries stop.** Remove the append from `_run_specialist()`. `insights.save()` is then
   the only writer.
2. **No model is offered the append tool.** `control.offered_to_models()` drops it by name. chat-ui
   still calls it for an operator's insight.
3. **The prompt gets the newest whole entries, up to 12,000 characters** (about 3,000 tokens). If older
   ones are left out, the prompt says how many and chat-ui logs a warning. The newest entry always goes
   in, cut at the limit if it is longer.
4. **The limit is in chat-ui**, in a small `specialist_memory.py`. `memory-mcp` and core still return
   the whole file, so nothing is hidden from other readers.
5. **`memory-mcp/archive_memory.py` moves the old entries.** It works like `link_incidents.py`: a dry
   run by default, and it refuses to run while memory-mcp does. With `--apply` it:
   - copies the files to `before-archive-<time>/` in the memory folder
   - appends the automatic entries to `archive/<specialist>.md` in the memory folder
   - then replaces each file with the entries that are left, in one step

   Only an entry whose text starts with `Session <8 hex digits>: ` moves. Everything else stays, also
   text the script can't place. A second run moves nothing.

## Files that change
- `chat-ui/multi_agent_loop.py`: decisions 1 and 3
- `chat-ui/specialist_memory.py` (new): the limit
- `chat-ui/control.py`: decision 2
- `memory-mcp/archive_memory.py` (new)
- `tests/test_specialist_memory.py`, `tests/test_archive_memory.py` (new)
- `tests/test_record_incidents.py`, `tests/test_tool_policy.py`
- `README.md`, `docs/ARCHITECTURE.md`: who writes the files, the limit and the script

## Other repos
None. Core's `SpecialistMemory.get()` stays as it is.

## Order of work
1. Stop both automatic writers, with tests.
2. The limit, with tests.
3. The script, tested on made-up files, then run on a scratch copy of both plants' files.
4. Docs.
5. After the release: run the script on the real files, only if the operator agrees.

## Risks
- **Operator text is lost.** The script copies first and writes the archive before it changes a file.
  A test checks that every byte of the original is in the archive or in the file that is left.
- **An operator's insight starts with `Session <id>: `.** It would move to the archive. It isn't lost,
  and the dry run counts what would move from each file.
- **A specialist did use the old entries.** #141's test runs hint at the opposite: 27 of 30 right with
  them and 149 of 150 without.
- **Until the script runs**, old entries still fill the limited part of the prompt.

## Rejected alternatives
- Skip automatic entries when reading, and leave the files alone: the rule would stay in the code for
  good, and the files would still not be what the operator sees as memory.
- Put the limit in core: it needs a core release first, and how much prompt to spend is the host's
  choice.
- Summarize the old entries with a model: most name the whole area, so a summary repeats the mistake.

## Proof
- A confident fault finding makes no append call, in a test that runs `_run_specialist()`.
- The append tool isn't in the list offered to models, and saving an insight still works.
- A 140 KB file gives at most 12,000 characters of entries, whole and newest, and a log line.
- On scratch copies: the dry run changes no file; `--apply` moves 1,080 and 379 entries; a mixed file
  keeps its operator insights; a second run moves nothing.
- `scripts/verify.sh` ends with `VERIFY OK`

## Changes during build
- **Insights are saved under the area's ID, not its name** (`backend._specialist_for_node()`). They went
  to `Intake.md` while the specialist reads `intake.md`. That only works where file names ignore case,
  so on Linux an operator's note never reached the specialist.
- The script's copy goes inside the memory folder and not beside it, so everything stays in one place.
- **`openai_loop.py` (local models) now uses `control.offered_to_models()` too.** It offered every tool
  the aggregator lists, the append tool and raw writes included. It still doesn't check for an approval
  when it calls a control tool. That is older than this issue and needs its own.
