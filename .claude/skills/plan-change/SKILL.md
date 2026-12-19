---
name: plan-change
description: Turn a GitHub issue (or a new idea) into a committed implementation plan before any code is written. Use when starting work on an issue, when the user says "plan #<n>", "let's work on #<n>", "start issue <n>", or describes a new feature or change to build in waterworks-ai. For bug fixes, use fix-bug instead.
---

# Plan a change

Nothing is implemented without a plan the user has accepted. The plan is a file in the
repo, so the next session (or a review) can read it instead of re-deriving it.

## 1. Pin down the intent (the GitHub issue)

- If the user gave an issue number: `gh issue view <n>`. If they described something new,
  draft the issue and show it to the user before running `gh issue create`.
- The issue body is the intent. It must say: **Problem**, **Outcome**, **Constraints**,
  **Open questions**. If any are missing or vague, ask the user. Do not fill them in by
  guessing. Update the body with `gh issue edit <n> --body-file <file>`.
- Mark it in progress: `gh issue edit <n> --add-assignee @me`.

## 2. Plan in read-only mode

Do not edit code during this step. Read what the change touches: CLAUDE.md sections,
docs/ARCHITECTURE.md, the relevant modules and their tests.

Write `docs/plans/gh-<n>-<short-slug>.md` from `docs/plans/_template.md`. Every
section is required; write "none" rather than deleting one. A plan is done when an
engineer who never saw this conversation could implement the change from it alone.

Before showing it, check the plan against:
- "Don't relitigate these" and "What not to touch" in CLAUDE.md
- fieldworks-core ownership: framework logic belongs upstream, not in this repo
- the approval flow, if the change touches control-mcp, tool annotations or `tool_dispatch.py`

## 3. Get the plan accepted

Show the plan, then say what is riskiest and which alternative you rejected and why.
Iterate until the user accepts it. Then:

```bash
git switch -c <type>/gh-<n>-<slug>   # if on main
git add docs/plans/<file> && git commit -m "Plan #<n>: <title>"
```

(Commit only if the user has asked you to commit in this session, or approves it now.)

## 4. Build against it

- Work through "Order of work". Run `scripts/verify.sh` after each step, not only at the end.
- If the implementation departs from the plan, update the plan file in the same commit
  and add a line under "Changes during build" saying why.
- Done = every item in the plan's "Proof" section shown passing + `scripts/verify.sh`
  ends with `VERIFY OK` + a local review using REVIEW.md. Set the plan's status to `done`.
- The PR body includes `Closes #<n>`, so merging it closes the issue. Do not close the
  issue by hand.
