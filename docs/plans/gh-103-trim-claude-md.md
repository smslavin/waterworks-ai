# Plan: Trim CLAUDE.md to session-critical rules

Issue: #103 · Status: done · Accepted: 2026-12-19

## Intent
CLAUDE.md is 32.6 KB (~8k tokens) and loads into every session, mostly reference material
and history. Cut it to ~12 KB of commands, conventions and one-line rules; move reference
material into docs/ where it fills gaps instead of duplicating them; lose no rule.

## Files that change
- `CLAUDE.md`: rewritten to the section list below. Target ≤ 12.5 KB.
- `docs/ARCHITECTURE.md`: new sections **Approval flow and grants**, **Audit log and
  action_events**, **Multi-plant (M10)** (SiteNav, fast status path, enterprise/ layout),
  one paragraph on knowledge/RAG ingest. Fix two drifted claims while there: step 7 says
  "SHA-256 hash chain" (it is HMAC-SHA256 keyed under `AUDIT_KEY`), and step 6 never
  mentions the execution grant. Line 175's "see the note at the top of CLAUDE.md" now
  points at the one-line framework rule that stays.
- `docs/MOBILE.md` (new): implementation detail for the PWA and Web Push (routes and their
  gates, `recent_alerts` buffer, desktop reconnect replay, plant chips, push event
  selection, TTL, executor, 404/410 pruning, VAPID key storage, iOS homescreen quirks,
  Tailscale Serve per-plant limit). Links to README's "Mobile page" for operator setup
  rather than repeating it.
- `tests/test_docs.py` (new): CLAUDE.md under 14,000 bytes; every relative link in
  CLAUDE.md, docs/ARCHITECTURE.md and docs/MOBILE.md resolves to an existing file.
- Comments that cite moved sections: `chat-ui/push.py:10` (→ docs/MOBILE.md),
  `chat-ui/session_store.py:255` (→ docs/ARCHITECTURE.md), `.claude/hooks/guard-data.sh:4`
  (heading name, if it changes).

Not changed: README.md, REVIEW.md, AGENTS.md, skills. Their CLAUDE.md references
("Don't relitigate these", "What not to touch", "How work flows here") keep those
headings verbatim.

## New CLAUDE.md, section by section

| Section | Treatment | ≈ bytes |
|---|---|---|
| Header | 2 lines: what this is; "no framework logic here, it belongs in fieldworks-core"; link to ARCHITECTURE.md. Migration history cut. | 400 |
| How work flows here | keep as is | 1,400 |
| Starting the stack | per-service `.venv` loop + `verify.sh --setup`; `./start.sh` / `./restart.sh <svc>` and their port-conflict check; `cargo install` each adapter separately; aggregator reads `backends.rendered.json`. Per-terminal command list dropped (README Quick start has it). | 1,300 |
| Port map | one compact table, plus "every port but the enterprise layer is per-plant, set in `.env`" | 600 |
| Layout gotchas (replaces Repo structure) | ~6 lines: `chat-ui/static` is build output; `chat-ui/mobile` has no build, bump `CACHE` in `sw.js`; `backends.json` is a template; `data/knowledge-docs` committed, rest generated; `enterprise/` runs once, not per plant. Link README#project-layout for the tree. | 700 |
| Key architecture decisions / Don't relitigate these | keep all 10, plus two promoted rules: site switching is a full navigation, never CORS between plant origins; `status_level` comes from the cached narrative, never from `monitor.py`'s threshold check | 2,600 |
| Multi-agent architecture | keep table and rules (always fan out to 4, `SPECIALIST_MAX_ROUNDS`, recolor gated on multi-agent) | 1,500 |
| FINDINGS block | template + rules (below) | 800 |
| Approval and auth (merges Approval flow + Network exposure) | rules only (below) | 1,300 |
| Audit log | rules only (below) | 700 |
| Testing / Frontend development | keep | 1,300 |
| What not to touch | keep | 400 |
| Smoke-testing touches real data | rules only (below); heading kept so guard-data.sh's reference holds | 600 |
| **Total** | | **≈ 13,600 → trim to ≤ 12,500 while writing** |

## Rule inventory

Every invariant in today's CLAUDE.md and where it ends up. "Line" = one line in the new
CLAUDE.md. Detail moves to the doc in the last column either way.

| ✓ | Rule | Ends up as | Detail moves to |
|---|---|---|---|
| ✓ | Specialist FINDINGS block exact format; prefill fallback stays | line | — |
| ✓ | One FINDINGS/SUMMARY parser, `fieldworks.agents.verdict`; read the `verdict` event, never regex text | line + `test_phase8_chatui.py`, `test_verdict.py` | ARCHITECTURE |
| ✓ | Approval grant bound to exact args; drift refused | line + `test_approval_flow.py` | ARCHITECTURE |
| ✓ | All Cascade/single-agent tool calls dispatch through `tool_dispatch.ToolCall` | line + `test_approval_flow.py` | ARCHITECTURE |
| ✓ | Every `@mcp.tool` passes `annotations=`; unannotated = needs approval = hidden | line + `test_tool_policy.py` | ARCHITECTURE |
| ✓ | Only `set_setpoint`/`clear_fault` approvable; `write_tag` excluded in backends.json | line | ARCHITECTURE |
| ✓ | Needs adapters ≥ 1.0.5 and aggregator ≥ 2.0 for annotations | line | — |
| ✓ | Loopback by default; non-loopback needs `WATERWORKS_API_TOKEN` | line | ARCHITECTURE |
| ✓ | New route must be gated or on auth.py's reviewed-open list | line + `test_route_gates.py` | — |
| ✓ | Read auth.py's docstring before extending the gate | line | — |
| ✓ | Tailscale Serve requires `WATERWORKS_REQUIRE_TOKEN=1` | line | MOBILE |
| ✓ | Reactive alarm broadcast before its diagnosis | line + `test_mobile.py::test_critical_alarm_is_broadcast_before_cascade` | ARCHITECTURE |
| ✓ | Mobile page is read-only; never approves or resolves | line | MOBILE |
| ✓ | Cross-plant links are full navigations, never cross-origin calls | line (with SiteNav rule) | MOBILE, ARCHITECTURE |
| ✓ | Bump `CACHE` in `sw.js` when a mobile shell file changes | line | — |
| ✓ | Push: `pywebpush` blocks → run in executor; `VAPID_SUBJECT` is `mailto:` or bare `https://host` | line (executor only; see Changes during build) | MOBILE |
| ✓ | `AUDIT_KEY` set-but-invalid raises, never falls back to plaintext | line + `test_audit.py` | ARCHITECTURE |
| ✓ | `rotate_log()`, never `clear_log()` | line | ARCHITECTURE |
| ✓ | Enterprise orchestrator forces its own audit path | `test_m10_orchestrator_audit.py` | ARCHITECTURE |
| ✓ | `action_events` row inserted before awaiting the operator; abandoned rows swept at startup | line + `test_action_events.py` | ARCHITECTURE |
| ✓ | `operator_id` never names a person; trust mode always SUPERVISED | line + `test_operator_identity.py` | ARCHITECTURE |
| ✓ | Missing enterprise.yaml field is an error, never skipped (gh-83) | `test_m10_diagnose_plant.py::test_site_missing_chat_ui_url_is_an_error_not_skipped` | ARCHITECTURE |
| ✓ | Federated read reports "unavailable", never empty history | `test_m10_query_history.py` | ARCHITECTURE |
| ✓ | memory-mcp defaults to real `data/`; override path env vars first | line | — |
| ✓ | Never `rm` under `data/`; dynamic graph layer is irrecoverable | line + `guard-data.sh` | — |
| ✓ | Services use `setup_logging` from fieldworks | kept in Key decisions + `test_service_logging.py` | — |
| ✓ | Don't edit `chat-ui/static/`, `mcp-aggregator/server/` | line + `guard-paths.sh` | — |
| ✓ | Topology-builder inference tests live in fieldworks-core | line (Testing) | — |

Cut with no destination: Phase status (history; git log and closed issues hold it), the
M8/adapter migration narrative, M9 description (one RAG paragraph goes to ARCHITECTURE).

## Order of work
1. `git switch main && git pull`, branch `docs/gh-103-trim-claude-md`. (The current
   checkout sits on the merged `chore/gh-issues-workflow` branch.)
2. Add `tests/test_docs.py` with the link check only; run it against today's docs
   (should pass).
3. Write `docs/MOBILE.md` and the new ARCHITECTURE.md sections, copying text out of
   CLAUDE.md before deleting anything. Fix the two drifted ARCHITECTURE claims.
4. Rewrite CLAUDE.md to the section table. Walk the rule inventory row by row and tick
   each one in this plan as it lands.
5. Add the size assertion to `tests/test_docs.py`. Update the three code/hook comments.
6. `scripts/verify.sh`; `wc -c CLAUDE.md`; review against REVIEW.md, paying attention to
   "a CLAUDE.md statement this change made false".

## Risks
- **A rule silently dropped.** Guarded by the inventory: built from a full read of today's
  file, ticked row by row in step 4, and checked again in review.
- **Detail lost in the move.** Step 3 copies before step 4 deletes, and the moved text
  lands in the same PR, so the diff shows each paragraph leaving one file and arriving in
  another.
- **Stale cross-references.** Comments in push.py, session_store.py and guard-data.sh cite
  CLAUDE.md sections; the headings REVIEW.md, AGENTS.md and the skills cite are kept
  verbatim. The link test catches broken relative links, not stale prose references, so
  step 5 also runs `grep -rn CLAUDE.md` again.
- **Regrowth.** The file reached 33 KB by accretion. The size test makes the next
  addition a conscious choice.
- **Hitting 12 KB costs too much.** The table adds to ~13.6 KB before tightening. If
  getting to 12 KB means cutting a rule, stop at ≤ 13 KB and say so in the PR.

## Rejected alternatives
- **Move the repo-structure tree into ARCHITECTURE.md** (as the issue proposes): README's
  "Project layout" already has a fuller, current version of the same tree, so this would
  add a third copy and break the issue's no-duplication constraint. The CLAUDE.md
  gotchas link README instead; only the enterprise/ behavior notes go to ARCHITECTURE.
- **Put mobile setup in docs/MOBILE.md**: README's "Mobile page" already covers operator
  setup. MOBILE.md takes the implementation detail only and links README for setup.
- **Split CLAUDE.md into nested per-directory CLAUDE.md files** (chat-ui/CLAUDE.md etc.):
  they load on demand, which helps, but approval/auth rules cross directories, and a rule
  that only appears after you happen to open a file is the failure we're trying to avoid.
  Worth reconsidering later for chat-ui/mobile-only detail.
- **No size test**: the issue doesn't require it, but nothing else stops regrowth.
  Cheap to drop if unwanted.

## Proof
- `wc -c CLAUDE.md` ≤ 12,500 (or ≤ 13,000 with the reason in the PR).
- Every row of the rule inventory is ticked, and each named test exists and passes.
- `tests/test_docs.py` passes: size budget plus relative links in all three docs.
- `grep -rn 'CLAUDE.md' --exclude-dir={.venv,node_modules,mcp-aggregator}` shows no
  reference to a heading that no longer exists.
- `scripts/verify.sh` ends with `VERIFY OK`.

## Changes during build
- Size assertion added in step 2 with the link check, not step 5: it failed red against the old file until the rewrite, which made the target visible from the start.
- `VAPID_SUBJECT`'s format stays in docs/MOBILE.md only, not as a CLAUDE.md line: `GET /api/push/key` returns a 503 naming what to set, so the mistake explains itself. Saved ~120 bytes toward the budget.
- Repo-structure enterprise/ notes went to ARCHITECTURE.md's new "Multi-plant (M10)" section; nothing was copied into ARCHITECTURE.md from README's tree (per Rejected alternatives).
- Final CLAUDE.md: 12,427 bytes (from 32,584).
