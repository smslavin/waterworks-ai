# waterworks-ai

Natural-language diagnostics for a simulated water treatment plant; the Fieldworks framework's reference implementation. **No framework logic lives here:** topology loading, prompts, verdict parsing, memory clients and inference come from `fieldworks-core` (pinned per service), and a change that would apply to any Fieldworks plant belongs upstream. This repo is config (`topology.yaml`, `simulator.yaml`), thin MCP wrappers, the Starlette backend and the Vue 3 frontend.

This file holds rules. The system map, approval and audit internals, and multi-plant detail are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); the mobile page and Web Push in [docs/MOBILE.md](docs/MOBILE.md); setup, demos and the repo tree in [README.md](README.md).

## How work flows here

1. **Intent** is a GitHub issue: problem, outcome, constraints, open questions. Assignee = in progress; a merged PR with `Closes #N` = done.
2. **Plan** before code. Features use the `plan-change` skill, which writes `docs/plans/gh-<n>-<slug>.md`; bugs use `fix-bug` (failing test first, then tests locked).
3. **Build** against the plan. If the work departs from it, update the plan file in the same commit.
4. **Verify**: `scripts/verify.sh` must end with `VERIFY OK`. Paste the output before calling anything done.
5. **Review** against `REVIEW.md` before merge.
6. **Parallel work**: one issue per git worktree (`claude --worktree gh-<n>`), and only when the plans touch different files. Assign each issue before starting so the board shows what is in flight.

The skills and most hooks come from the `dev-workflow` plugin, which `.claude/settings.json` enables. Install it once per machine: `claude plugin marketplace add smslavin/dev-workflow`, then `claude plugin install dev-workflow@dev-workflow`. Its hooks read `.claude/workflow.json`: no edits to `chat-ui/static/` or the `mcp-aggregator/server/` submodule, black on every edited `.py`, and no test edits while `.claude/state/tests-locked` exists. The repo's own `.claude/hooks/guard-data.sh` blocks deleting under `data/`. When the same mistake happens twice, add the correction here, or add a test or hook if it must always hold. Keep this file to rules: `tests/test_docs.py` caps it at 14 KB.

## Starting the stack

A fresh checkout (including a second plant's) needs a `.venv` in every service dir (`uv run` won't create one); a missing one shows as `FAILED` + `ModuleNotFoundError`:

```bash
for d in simulator mqtt-influx-bridge influxdb-mcp audit-mcp control-mcp memory-mcp topology-builder chat-ui mcp-aggregator/server; do
  (cd "$d" && uv venv .venv && uv pip install -r requirements.txt)
done
(cd chat-ui/frontend && npm install)
scripts/verify.sh --setup   # root .venv for tests/lint, matching CI
git submodule update --init --recursive
cargo install mqtt-mcp
cargo install opcua-mcp     # separately: the two-crate form can skip one
docker compose up -d        # Mosquitto, InfluxDB, Grafana
./start.sh                  # everything else; ./restart.sh <service> for one
```

`start.sh` refuses to start if a port is taken (naming the holder's pid, usually an orphan) and reports each service OK/FAILED with its log tail (`scripts/lib/supervise.sh`). The aggregator reads `backends.rendered.json`, rendered from the `backends.json` template and `.env`.

**Ports:** chat-ui 8080 · influxdb-mcp 8003 · audit-mcp 8004 · control-mcp 8005 · memory-mcp 8006 · topology-builder 8007 · aggregator 8100 · simulator HTTP 8090 · OPC-UA 4840 · MQTT 1883 · InfluxDB 8086 · Grafana 3000 · enterprise: orchestrator 8020, diagnose_plant_mcp 8200, query_history_mcp 8201. mqtt-mcp/opcua-mcp have no port: the aggregator spawns them over stdio. Every port except the enterprise layer's is per-plant, overridden in that checkout's `.env`; the enterprise layer runs once, from `enterprise/`'s own start.sh.

**Layout** ([full tree](README.md#project-layout)): `chat-ui/mobile/` has no build, so edit in place and bump `CACHE` in `sw.js` when a shell file changes. Under `data/`, `knowledge-docs/` is committed source; the rest is generated state.

## Key architecture decisions

**Don't relitigate these:**

- **paho-mqtt over aiomqtt**: `loop_start()` background thread is correct for a publisher. aiomqtt adds a layer with no benefit here.
- **MCP submodules**: never copy files from `mcp-aggregator/`. Update with `git submodule update --remote`.
- **mqtt-mcp/opcua-mcp connection**: the Rust adapters don't auto-connect. `backend.py`'s `lifespan` fires `mqtt__connect` in the background with bounded retry (absorbs the startup race). Nothing calls `opcua__*` tools.
- **topology.yaml is the source of truth** for equipment, fault modes and specialist scope (fieldworks-core spec schema). `simulator/topology.py` and `chat-ui/topology.py` are shims over root `topology.py` → `fieldworks.topology.load()`. Simulator-only mechanics (lo/hi/step/initial/flip, per-instance overrides) go in `simulator.yaml`, so topology.yaml stays a clean spec example (the spec cites it).
- **OPC-UA excluded from specialists**: MQTT and OPC-UA expose the same data; specialists use MQTT only.
- **Logging**: every service calls `fieldworks.service_logging.setup_logging(__file__, "<name>")`; `tests/test_service_logging.py` fails if one sets up its own.
- **Named Docker volumes**: data survives `docker compose down`. Wipe with `docker compose down -v`.
- **Fault injection is per-instance** at runtime: `POST /fault?target=RawWater_01&mode=suction_starvation`; clear with `mode=normal`.
- **Setpoints**: `POST /setpoint` on `:8090` alongside `/fault`.
- **Tool result truncation**: results capped at 8,000 chars in conversation history to prevent InfluxDB payload explosion.
- **Current fault status is NOT injected into the system prompt** — the AI must discover faults through tool calls. This is intentional for demo quality.
- **Switching plants is a full browser navigation** to the other plant's `chat_ui_url` (SiteNav and mobile chips alike), never a cross-origin call: no CORS between plant origins with an actuation path. In-app switching is deferred (#7).
- **Plant status comes from a real diagnosis**: `status_heartbeat.py` parses `status_level` from its cached narrative, never from `monitor.py`'s threshold check (numeric excursions only; it just decides when to pay for a real check).

## Multi-agent architecture

One aggregator at :8100 (submodule pinned at v3.0.0). Specialist tool isolation is a Python filter on the tool list before each API call, not separate aggregator instances.

| Specialist | Model | Units | Tools |
|---|---|---|---|
| Intake | Haiku | RawWater_01/02 | mqtt + influxdb |
| Treatment | Haiku | Clarifier_01, UV_01/02, Chlorine_01, Fluoride_01 | mqtt + influxdb |
| Distribution | Haiku | HighService_01/02, FinishedWater_01 | mqtt + influxdb |
| Historian | Haiku | (all, historical) | influxdb + memory (DuckDB) |
| Cascade (orchestrator) | Sonnet | — | control__* + audit__* (follow-ups: + scan, query) |

Specialists run in parallel via `asyncio.gather()`. Always fan out to all 4 — no orchestrator dispatch step. Multi-agent mode is disabled until LadybugDB has a committed topology.

Each specialist is capped at `SPECIALIST_MAX_ROUNDS` (4) tool rounds; unbounded loops caused every "slow"/"timeout" report. Hitting the cap triggers the same `_ensure_findings()` fallback as a missing FINDINGS block.

FINDINGS recolor topology-graph nodes (`stores/topology.ts`) in multi-agent mode only: the enterprise region proxy forwards other plants' specialist ids under the same names.

## FINDINGS block

Every specialist ends with exactly:
```
FINDINGS:
Status: Normal | Anomaly Detected | Fault Detected
Confidence: 0.0–1.0
Affected units: none | names
Key observations:
- ...
```
If the block is missing, `multi_agent_loop.py` makes a cheap follow-up call with assistant prefill `"FINDINGS:\nStatus:"` to force it. Do not remove this fallback.

- **One parser, in the framework** (`fieldworks.agents.verdict`). Never regex verdict text here (gh-25 removed five drifted copies); read the `verdict` event `chat-ui/verdict.py`'s `annotate()` emits on every `/api/chat` stream.
- **Follow-up turns** (`verdict.is_follow_up`) add `FOLLOW_UP_INSTRUCTION` after the cached system block and may carry no block: the last status stands, and the session records status NULL, never a guess (`tests/test_follow_ups.py`). Never send it to a fanned-out specialist. Cascade's needs a live scan that turn (`tests/test_follow_up_readings.py`).
- Core's prompt builders append the instructions; only our Historian prompt adds `FINDINGS_INSTRUCTION` itself (`tests/test_phase8_chatui.py`: each block exactly once).

## Approval and auth

How it works: [ARCHITECTURE.md](docs/ARCHITECTURE.md#approval-flow-and-grants). Rules:

- **The grant executes, not the approval**: one-time, bound to the exact proposed args; a drifted call (rounded value, other target) is refused, never coerced.
- **One dispatch path**: single-agent (Claude or local) and both Cascade paths call tools through `chat-ui/tool_dispatch.py` (`ToolCall`); specialists never get control tools. Don't add another path (`tests/test_approval_flow.py`).
- **Every `@mcp.tool` passes `annotations=`** (`tests/test_tool_policy.py`). Unless `readOnlyHint=true` or `destructiveHint=false` a tool needs approval, and only `control__set_setpoint`/`control__clear_fault` are approvable, so the rest are hidden from models. Needs fieldworks-adapters ≥ 1.1.0, mcp-aggregator ≥ 2.0. `backends.json` also blocks `write_tag`.
- **Loopback by default** (`BIND_HOST`, chat-ui and :8090). Exposed, chat-ui requires `WATERWORKS_API_TOKEN` on state-changing and operator-content routes; behind Tailscale Serve (which arrives on loopback) set `WATERWORKS_REQUIRE_TOKEN=1`.
- **Every new route is gated or on `auth.py`'s reviewed-open list** (`tests/test_route_gates.py`). It's a shared secret, not a login system: read `auth.py`'s docstring before extending it.
- **Reactive alarms broadcast before their diagnosis** (`tests/test_mobile.py::test_critical_alarm_is_broadcast_before_cascade`).
- **The mobile page is read-only**: it never approves or resolves. `push.py` sends from an executor (`pywebpush` blocks). See [docs/MOBILE.md](docs/MOBILE.md).

## Audit log

Detail: [ARCHITECTURE.md](docs/ARCHITECTURE.md#audit-log-and-action_events). Rules:

- `AUDIT_KEY` set but invalid raises at import; it never falls back to plaintext (`tests/test_audit.py`).
- Rotate with `rotate_log()`, never `clear_log()`; the chain must span the rotation. `log()` does it at `AUDIT_MAX_BYTES`. Never read the whole file: use `_tail_lines()`.
- The enterprise orchestrator writes its own `enterprise/orchestrator/audit.jsonl`, never a plant's (`tests/test_m10_orchestrator_audit.py`).
- `action_events`: insert the proposal row *before* awaiting the operator; `recover_abandoned_actions()` sweeps stale `pending` rows at startup; denials get the same shape as approvals (`tests/test_action_events.py`).
- `operator_id`/`auth_method` never name a person (`tests/test_operator_identity.py`). Trust mode is always `SUPERVISED`.

## Testing

```bash
scripts/verify.sh          # black, bandit, pytest; plus frontend checks if chat-ui/frontend changed vs main
scripts/verify.sh --all    # always include frontend (vue-tsc, oxlint, eslint, vitest)
```

Healthy output ends with `VERIFY OK` (~470 passed in ~15s), using the root `.venv` that matches CI; a system `pytest` fails at collection. If a test fails, fix the code, not the test; never skip or delete a failing test.

`tests/conftest.py` gives a fresh LadybugDB via `tmp_path`, a seeded simulator and DuckDB. MCP tool functions are called directly, no SSE. Agent-loop tests (real API calls) are a separate slow suite; keep them out of the unit run. Topology-builder's inference tests live in fieldworks-core.

**UI changes get a browser check before they're called done**: `node scripts/ui-check.mjs` drives the running stack in headless Chromium and screenshots the node panel per turn. It replays recorded `/api/chat` streams from `scripts/ui-fixtures/` by default (add one for the case at hand); `--live` runs a real diagnosis. Look at the screenshots; vitest under jsdom doesn't lay anything out.

## Frontend development

Source in `chat-ui/frontend/`; the backend serves the build from `chat-ui/static/` (never edit that). From `chat-ui/frontend/`:

```bash
npm run build        # outputs to ../static; backend picks it up immediately
npm run dev          # http://localhost:5173, proxies /api/* to :8080
npm run test:unit    # Vitest, watch mode (verify.sh uses `vitest run`)
npm run type-check   # vue-tsc
```

## What not to touch

- `simulator/simulator.py` main loop — stable, don't refactor without a reason
- `mcp-aggregator/server/` — this is a submodule; changes belong upstream
- `backends.json` lives in `mcp-aggregator/` (not the submodule `server/` directory). It's a template — set per-plant ports in `.env`, never by editing it

## Smoke-testing services touches real data by default — redirect paths first

`memory-mcp/server.py` (and anything importing it) defaults `LADYBUG_DB_PATH`, `DUCKDB_PATH`, `KNOWLEDGE_DUCKDB_PATH`, `SPECIALIST_MEMORY_DIR` and `KNOWLEDGE_DOCS_DIR` to the real `data/`, and writes there as soon as it loads or its lifespan runs. No dry-run mode: point all five at a scratch dir first.

The same holds for `chat-ui/audit.py`: importing it, directly or through `backend`, `claude_loop` or any loop, appends `audit_log_opened` to the real `chat-ui/audit.jsonl`, in plaintext if `.env` isn't loaded, which breaks the hash chain. Set `AUDIT_LOG_PATH` to a scratch file for any one-off script that imports chat-ui modules (tests get this from `tests/conftest.py`, gh-106).

Never `rm` under `data/` unless you created those paths. The static graph and DuckDB cache rebuild, but LadybugDB's dynamic layer (`Incident`/`Observation`/`OperatorDecision` from real sessions) has no other source.
