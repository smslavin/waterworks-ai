---
name: fix-bug
description: Fix a bug test-first, with the reproducing test locked so the fix cannot weaken it. Use when the user asks to fix a bug, a bead of type bug, a failing behavior, a regression, or a GitHub issue labeled bug in waterworks-ai.
---

# Fix a bug, test first

A test that existed before the fix, and that the fix was not allowed to edit, is the
proof the bug is gone.

## 1. Intent

`bd show <id>` (or create a bug bead with what the user described: observed behavior,
expected behavior, how to reproduce). `bd update <id> --claim`.

## 2. Reproduce as a failing test

- Write the smallest test that reproduces the bug. Python → `tests/test_<area>.py`;
  frontend → next to the component as `*.test.ts`.
- Run only that test and confirm it fails **for the reason in the bug report**, not on
  an import error or a fixture problem. Show the failure output to the user.
- If you cannot reproduce it, stop and say so. Do not write a fix for a bug you have
  not seen fail.
- Commit the test alone (with the user's go-ahead): `Add failing test for <bead-id>`.

## 3. Lock the tests

```bash
mkdir -p .claude/state && echo "<bead-id>" > .claude/state/tests-locked
```

From now on the guard-paths hook blocks edits to test files. If you come to believe the
test is wrong, stop and tell the user. Do not look for ways around the lock.

## 4. Fix

Change the code until the new test passes. Then run `scripts/verify.sh` and
paste the output. It must end with `VERIFY OK`.

## 5. Unlock and close

```bash
rm .claude/state/tests-locked
```

Review the diff against REVIEW.md. If this bug class has now bitten twice, add a line
to CLAUDE.md (a convention) or a test or hook (a rule that must always hold), and say
which in the summary. Then `bd close <id>`.

A bug fix that needs more than a few lines of design goes through plan-change after
step 2: the committed failing test becomes the plan's "Proof".
