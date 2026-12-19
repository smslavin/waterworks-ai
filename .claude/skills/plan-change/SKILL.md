---
name: plan-change
description: Turn a beads issue (or a new idea) into a committed implementation plan before any code is written. Use when starting work on a bead, when the user says "plan <bead-id>", "let's work on <bead-id>", "start <bead-id>", or describes a new feature or change to build in waterworks-ai. For bug fixes, use fix-bug instead.
---

# Plan a change

Nothing is implemented without a plan the user has accepted. The plan is a file in the
repo, so the next session (or a review) can read it instead of re-deriving it.

## 1. Pin down the intent (the bead)

- If the user gave a bead id: `bd show <id>`. If they described something new, draft a
  bead and show it to the user before creating it with `bd create`.
- The bead description is the intent. It must say: **Problem**, **Outcome**,
  **Constraints**, **Open questions**. If any are missing or vague, ask the user. Do not
  fill them in by guessing. Update the bead with `bd update <id> --description`.
- `bd update <id> --claim`.

## 2. Plan in read-only mode

Do not edit code during this step. Read what the change touches: CLAUDE.md sections,
docs/ARCHITECTURE.md, the relevant modules and their tests.

Write `docs/plans/<bead-id>-<short-slug>.md` from `docs/plans/_template.md`. Every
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
git switch -c <type>/<bead-id>-<slug>   # if on main
git add docs/plans/<file> && git commit -m "Plan <bead-id>: <title>"
```

(Commit only if the user has asked you to commit in this session, or approves it now.)

## 4. Build against it

- Work through "Order of work". Run `scripts/verify.sh` after each step, not only at the end.
- If the implementation departs from the plan, update the plan file in the same commit
  and add a line under "Changes during build" saying why.
- Done = every item in the plan's "Proof" section shown passing + `scripts/verify.sh`
  ends with `VERIFY OK` + a local review using REVIEW.md. Then set the plan's status to
  `done` and `bd close <id>`.
