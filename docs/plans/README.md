# Plans

One file per change, named `<bead-id>-<slug>.md`, written from `_template.md` by the
`plan-change` skill before any code is written.

Where each artifact lives:

| Artifact | Home |
|---|---|
| Intent: problem, outcome, constraints | the beads issue (`bd show <id>`) |
| Plan: files, order, risks, proof | `docs/plans/<bead-id>-<slug>.md` |
| Conventions, gotchas | `CLAUDE.md` |
| Rules that must always hold | tests, or hooks in `.claude/hooks/` |
| Review policy | `REVIEW.md` |

A plan stays in the repo after its change merges. Together with the bead and the PR, it
records what was asked for, what was decided, and what shipped.
