# Plan: Memory badges survive a hard refresh

Issue: #100 · Status: accepted · Accepted: 2026-12-20

## Intent
Topology node memory badges (`hasMemory`/`saveCount` in `stores/topology.ts`) live only
in Pinia, so a hard refresh zeroes them even though the saves persist. After this
change the badges survive a reload and match what was actually saved.

## Root cause
`POST /api/insight` sends each save to one of four stores, depending on its category:
LadybugDB (`memory__record_observation`), a specialist memory file, the audit log, or
`insight_reviews` (queued for review). None of them can answer "how many insights does
node X have": specialist-memory lines aren't keyed by node, the audit log is encrypted
JSONL, and LadybugDB `Observation`s also include ones the AI wrote. The frontend never
asks anyway: `loadTopology()` seeds `saveCount: 0` for every node.

A second, smaller fault feeds the same symptom. `saveInsight()` bumps the badge before
the request and ignores the response. `fetch` doesn't throw on HTTP errors, so a save
the backend refused with 502 still shows as saved until the next reload.

## Decisions (recorded in the issue)
- A review queued for an engineer counts as a save. The badge means "an operator
  left an insight on this node".
- A failed save is not counted, and the UI rolls its optimistic bump back.

## Files that change
- `chat-ui/insights.py`: `save()` appends one row to a new `insight_saves` table
  (`node_id`, `category_id`, `target`, `saved_at`) after the target write succeeds,
  for queued and direct saves alike. The table is created on first use with
  `CREATE TABLE IF NOT EXISTS`, because `insight_reviews` depends on audit-mcp having
  started and this table shouldn't. New `node_counts(db_path) -> dict[str, int]`.
- `chat-ui/backend.py`: `GET /api/insight/node-states` → `{node_id: count}`, with
  `@auth.require` (it reports operator activity). Failures return 502 and
  `insights.ReadFailed`, as `reviews_endpoint` does.
- `chat-ui/frontend/src/stores/topology.ts`: `loadNodeStates()` fetches the counts with
  `authFetch` and sets `saveCount`/`hasMemory`; it keeps the current badges on any
  error. `saveInsight()` keeps the optimistic bump, and undoes it if the response
  isn't `ok` or the request throws.
- `chat-ui/frontend/src/App.vue`: call `topo.loadNodeStates()` right after
  `await topo.loadTopology()`. It has to come after, because `loadTopology()` replaces
  every node with `saveCount: 0`.
- Tests (already written, failing; see Proof): `tests/test_insights.py`,
  `chat-ui/frontend/src/tests/composables/useTopologyStore.test.ts`.

## Order of work
1. Commit the failing tests alone (`Add failing test for #100`), then lock tests:
   `echo "#100" > .claude/state/tests-locked`.
2. Backend: the `insight_saves` table, the write in `save()`, `node_counts()`, then the route.
   Run `scripts/verify.sh`.
3. Frontend: `loadNodeStates()`, rollback in `saveInsight()`, the App.vue call.
   Run `scripts/verify.sh --all`.
4. Unlock tests, review against REVIEW.md (Safety: the new route is gated).

## Risks
- **Saves made before this ships aren't counted**: nothing recorded them per node.
  Only `insight_reviews` could be backfilled, and only partially, so we don't backfill.
  Badges start counting from the deploy. The issue says the demo isn't blocked.
- **Count write fails after the target write succeeds.** The insight is saved but not
  counted. `save()` logs it and still answers `ok`: under-counting a badge is better
  than telling the operator a stored insight failed.
- **Hydration order.** `loadNodeStates()` before `loadTopology()` finishes would be
  wiped. App.vue awaits `loadTopology()` first; the call order is the guard.
- **Route gating.** `tests/test_route_gates.py` sweeps every route, so leaving the gate
  off fails verify.

## Rejected alternatives
- **Count from the four targets**: specialist memory isn't keyed by node, the audit log
  would need a full decrypt-and-scan, and LadybugDB mixes operator and AI observations.
- **localStorage**: each browser would keep its own count, so a second desktop wouldn't
  match the backend. The outcome asks for badges that "match what is actually saved".
- **Bump the badge only after the response** (no optimistic update): existing store
  tests pin the immediate update, and rolling back on failure gives the same accuracy.

## Proof
- `tests/test_insights.py::test_saved_insights_are_counted_per_node_after_reload`
  and `::test_failed_save_is_not_counted` pass. Both fail today with 404.
- `useTopologyStore.test.ts` › "memory badges survive a reload (gh-100)": 3 tests pass.
  They fail today (`loadNodeStates is not a function`, no rollback).
- `tests/test_route_gates.py` passes with the new route gated.
- `scripts/verify.sh --all` ends with `VERIFY OK`.
- Manual: save an insight on a node, hard-refresh, and the badge still shows the count.

## Changes during build
- `chat-ui/static/` rebuilt (`npm run build`) and committed with the source, as earlier frontend changes in this repo do. The plan's file list left it out.
- Manual check run against the API, not a browser: chat-ui alone on :8099 with `METRICS_DB_PATH`/`AUDIT_LOG_PATH` in a scratch dir. Two saves → `{"UV_01": 2}`; a third save refused with 502 (aggregator down) wasn't counted. The badge-after-refresh check in a browser is still to do before merge.
- Known nit, left as is: a save during the first second of a page load can be overwritten by the hydrating count, off by one until the next load. Never double-counts.
