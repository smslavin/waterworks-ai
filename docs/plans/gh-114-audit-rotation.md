# Plan: Rotate the audit log automatically and read only its tail

Issue: #114 · Status: done · Accepted: 2026-12-25

## Intent
`audit.jsonl` grows until someone clicks clear, and the whole file is read at import and on
every `GET /api/audit`. Rotate it by size, and read only the end of the file.

## What the log holds (measured 2026-12-25)
The live file is 255 MB and the 22 archives total about 1.2 GB. In the plaintext records, tool
results are 98% of the bytes (9.8 of 10.0 MB). That is deliberate: `tool_dispatch.py` caps
results in conversation history and keeps the full text in the audit record.

## Decisions (the issue's open questions)
- **Trigger**: size only. `AUDIT_MAX_BYTES`, default 50 MB (about 3,400 records at 15 KB);
  `0` turns it off; an invalid value raises at import. `log()` checks before each write.
- **Rotation record**: `log_rotated` gains `trigger`: `"size"` or `"operator"`.
- **Record size**: keep logging full tool results. Capping them loses evidence.
- **Archive retention**: out of scope. Nothing here deletes or compresses an archive.

## How it works
- `_tail_lines(path, n)` reads blocks backwards from the end until it has `n` lines.
  `_load_state()` asks for 1 and `read_log()` for `limit`.
- `rotate_log()`'s body moves to a helper that runs with the lock already held, so `log()`
  can rotate and write as one step. `rotate_log()` stays the public call.
- After a size rotation the live file is nearly empty, so `read_log()` continues into the
  archive when the live file starts with a `log_rotated` record whose trigger is `size`.
  After an operator's clear it doesn't, so the page still looks cleared.
- The first start after this ships archives the current 255 MB file.

## Files that change
- `chat-ui/audit.py`: all of the above.
- `chat-ui/backend.py`: the clear route passes `trigger="operator"`.
- `tests/test_audit.py`: new tests; existing ones unchanged.
- `.env.example`, `docs/ARCHITECTURE.md` (Rotation), `CLAUDE.md` (one line).
- `enterprise/orchestrator/`: no change; it imports the same module.

## Order of work
1. `_tail_lines()` and its two callers, with tests.
2. The locked rotation helper, unique archive names, `trigger`, with tests.
3. The size check in `log()`, and `read_log()` across a size rotation, with tests.
4. Docs, `scripts/verify.sh`, review against `REVIEW.md`.

## Risks
- **An archive gets overwritten.** Names have one-second resolution and `rename()` replaces
  an existing file, so two rotations in one second lose records. This can already happen
  today. Guard: add a numeric suffix when the name is taken.
- **A failed rotation stops auditing.** If the rename fails, `log()` warns and keeps writing
  to the current file, with the chain state unchanged.
- **Two processes on one log.** They already break each other's chain; this doesn't change
  that. Tests keep using their own `AUDIT_LOG_PATH`.
- **"Download JSONL" covers only the live file**, so after a rotation it holds less. Noted in
  ARCHITECTURE.md.

## Rejected alternatives
- **Daily rotation**: quiet days make tiny files, and one busy day can still pass 400 MB.
- **Checking only at startup**: a long-running process would grow without limit.
- **Python's `RotatingFileHandler`**: it renames and deletes old files, and knows nothing of
  the hash chain.

## Proof
- `tests/test_audit.py`, new:
  - rotates when the limit is reached, and `audit_verify` passes across it, encrypted and plaintext
  - no record lost over several rotations, including within one second
  - state recovery and `read_log()` on a large file read a bounded number of bytes
  - tail reading handles a line longer than one block and a multi-byte character on a block edge
  - `read_log()` spans a size rotation but not an operator's clear
  - a failed rename still writes the record
- Existing audit and orchestrator-audit tests pass unchanged.
- On a scratch copy of the 255 MB log: import and `read_log()` timed before and after.
- `scripts/verify.sh` ends with `VERIFY OK`.

## Changes during build
- Measured on a scratch copy of the 255 MB log: import 0.23 s to 0.01 s (including the rotation), `read_log()` 0.13 s to 0.005 s, peak memory 436 MB to 29 MB.
