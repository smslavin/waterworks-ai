# Plans

One file per change, named `gh-<n>-<slug>.md`, written from `_template.md` by the
`plan-change` skill before any code is written.

Where each artifact lives:

| Artifact | Home |
|---|---|
| Intent: problem, outcome, constraints | the GitHub issue (`gh issue view <n>`) |
| Plan: files, order, risks, proof | `docs/plans/gh-<n>-<slug>.md` |
| Conventions, gotchas | `CLAUDE.md` |
| Rules that must always hold | tests, `scripts/verify.sh`, or `.claude/workflow.json` (enforced by the dev-workflow plugin's hooks) |
| Review policy | `REVIEW.md` |

A plan stays in the repo after its change merges. Together with the issue and the PR, it
records what was asked for, what was decided, and what shipped.
