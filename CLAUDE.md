# waterworks-ai

Open source industrial AI demo stack: natural language diagnostics for a simulated water treatment plant using only open source components and public protocols. Reference implementation of the Fieldworks framework.

For the system-level picture (service map, request lifecycle, always-on layers) see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). This file covers decisions, gotchas, and things not to touch.

**Depends on fieldworks-core** (PyPI package, version-pinned per-service in each `requirements.txt`) as of the M8 port (v2.0.0): topology loading, specialist/orchestrator/Deadband prompts, LadybugDB/DuckDB/specialist-memory clients, and topology-builder's inference engine all come from the framework now. No framework logic remains in this repo — only topology.yaml/simulator.yaml config, thin MCP server wrappers, the Starlette backend, and the Vue 3 frontend. **MQTT/OPC-UA adapters** (fieldworks-core#14/#21, 2026-07-19): swapped from the old `mcp-servers/` Python submodule to the Rust `fieldworks-adapters` binaries (`mqtt-mcp`, `opcua-mcp`), installed via `cargo install` and spawned by the aggregator itself as stdio subprocesses (see `mcp-aggregator/backends.json`). The `mcp-servers` submodule is gone — nothing in this repo uses it anymore. `topology-builder/discovery.py`'s crawler still bypasses the aggregator entirely — its own direct paho-mqtt/asyncua clients, not MCP tool calls at all — pending fieldworks-core#22.

## How work flows here

1. **Intent** is a beads issue: problem, outcome, constraints, open questions.
2. **Plan** before code. Features use the `plan-change` skill, which writes `docs/plans/<bead-id>-<slug>.md`; bugs use `fix-bug` (failing test first, then tests locked).
3. **Build** against the plan. If the work departs from it, update the plan file in the same commit.
4. **Verify**: `scripts/verify.sh` must end with `VERIFY OK`. Paste the output before calling anything done.
5. **Review** against `REVIEW.md` before merge.

Hooks in `.claude/hooks/` enforce some rules: no edits to `chat-ui/static/` or the `mcp-aggregator/server/` submodule, no deleting under `data/`, black on every edited `.py`, and no test edits while `.claude/state/tests-locked` exists. When the same mistake happens twice, add the correction here, or add a test or hook if it must always hold.

## Starting the stack

**Fresh checkout (including a second plant's checkout):** every service dir needs its own `.venv`, since `uv run` won't create one from a bare `requirements.txt`. Missing venvs show up as `FAILED` + `ModuleNotFoundError` in start.sh's report:

```bash
for d in simulator mqtt-influx-bridge influxdb-mcp audit-mcp control-mcp memory-mcp topology-builder chat-ui mcp-aggregator/server; do
  (cd "$d" && uv venv .venv && uv pip install -r requirements.txt)
done
(cd chat-ui/frontend && npm install)
scripts/verify.sh --setup   # root .venv for tests/lint, matching CI
```

```bash
# 1. Infrastructure (Mosquitto :1883, InfluxDB :8086, Grafana :3000)
docker compose up -d

# 2. Submodules (if not yet initialized)
git submodule update --init --recursive

# 2b. mqtt-mcp/opcua-mcp binaries (if not yet installed) — the aggregator spawns
#     these itself as stdio subprocesses, no separate terminal needed for them:
cargo install mqtt-mcp
cargo install opcua-mcp   # separately: the two-crate form can skip one

# 3. Each service — run in separate terminals from its directory with uv:
cd simulator         && uv run python simulator.py
cd mqtt-influx-bridge && uv run python bridge.py
cd influxdb-mcp      && uv run python server.py
cd audit-mcp         && uv run python server.py
cd control-mcp       && uv run python server.py
cd memory-mcp        && uv run python server.py
cd topology-builder  && uv run python server.py
cd mcp-aggregator/server && BACKENDS_FILE=../backends.rendered.json uv run python server.py   # rendered by start.sh / ./restart.sh aggregator
cd chat-ui           && uv run python backend.py
```

Chat UI: http://localhost:8080  
Dashboard overview: open `dashboard.html` in browser.

`./start.sh` does all of the above in one terminal. Before launching it refuses to start if any service port is already taken (naming the holder's pid — usually an orphan from an interrupted run); after launching it reports each service as OK or FAILED with the tail of `logs/<service>.log`. `./restart.sh <service>` runs the same checks for one service. Helpers live in `scripts/lib/supervise.sh` (`tests/test_supervise.py`).

## Port map

| Service | Port |
|---|---|
| Chat UI | 8080 |
| mqtt-mcp / opcua-mcp | none — stdio, spawned by the aggregator |
| influxdb-mcp | 8003 |
| audit-mcp | 8004 |
| control-mcp | 8005 |
| memory-mcp | 8006 |
| topology-builder | 8007 |
| mcp-aggregator | 8100 |
| Simulator HTTP (fault/setpoint) | 8090 |
| OPC-UA | 4840 |
| Mosquitto MQTT | 1883 |
| InfluxDB | 8086 |
| Grafana | 3000 |
| diagnose_plant_mcp (enterprise, M10) | 8200 |
| query_history_mcp (enterprise, M10) | 8201 |
| Enterprise orchestrator (M10) | 8020 |

M10 multi-plant: every port above except the enterprise layer is per-plant —
a second plant runs a full second checkout with its own `.env` overriding
each one (see `enterprise.yaml`, `plant_registry.py`). The enterprise layer
itself runs once, shared across every plant it's configured to reach.

**M10 Phase 4 — SiteNav wiring**: `chat-ui/backend.py` exposes `GET /api/site`
(this plant's own `SITE_ID`/`SITE_NAME`/`REGION_NAME`) and `GET /api/sites`
(server-side proxy of the enterprise orchestrator's `/api/sites`, so the
orchestrator's URL stays backend config, not a second CORS surface). The
frontend's `SiteNav.vue` uses these to seed `stores/ui.ts`'s `activeSite`/
`activeRegion` and to list real cross-plant sites. **Switching sites is a
full browser navigation** to the target plant's own `chat_ui_url`, not an
in-app API repoint — deliberately, to avoid opening CORS between plant
origins on a system with an actuation path (`control-mcp`'s `set_setpoint`).
Only this plant's own area-status dots in `SiteNav.vue` are real (sourced
from `stores/topology.ts`); other plants show no dots (no live cross-plant
health fetch exists yet). Live in-app switching (the CORS-based version) is
deferred — see smslavin/waterworks-ai#7.

**Fast status path**: `chat-ui/status_heartbeat.py` runs a periodic (default
15 min) background diagnosis and caches the result via
`session_store.upsert_plant_status()`, exposed as `GET /api/plant-status`
and proxied to the enterprise orchestrator as the `get_plant_status(site_id)`
tool in `diagnose_plant_mcp`. The orchestrator defaults to this fast path for
overview/status questions and only reaches for the slow live `diagnose_plant`
path for genuine drill-down — verified live at 28s vs. 1-5+ min for an
"overall status across the enterprise" question. `status_level` is always
parsed from the cached narrative itself, never from `monitor.py`'s cheap
threshold check directly — the threshold check only sees numeric excursions,
not discrete equipment state, and live testing showed it disagree with a real
diagnosis. It's used only as a trigger signal for *when* to pay for a real
check, with `STATUS_HEARTBEAT_MAX_STALE_TICKS` (default 4×15min = 1hr) as a
backstop for what it can't see at all.

## Repo structure

```
simulator/          simulator.py (entrypoint), generators.py, faults.py, instances.py, topology.py
influxdb-mcp/       MCPServer: write_point, query, list_measurements
audit-mcp/          MCPServer: list_incidents, get_session_summary, query_history, query_by_equipment
control-mcp/        MCPServer: propose_action (intercepted), set_setpoint, clear_fault
memory-mcp/         MCPServer: LadybugDB graph + DuckDB analytical/knowledge (RAG) queries
topology-builder/   MCPServer: MQTT/OPC-UA discovery, inference, LadybugDB seeding
mqtt-influx-bridge/ Paho subscriber → batched InfluxDB writes
chat-ui/            backend.py, claude_loop.py, multi_agent_loop.py, openai_loop.py,
                    mcp_client.py, session_store.py, control.py, metrics.py, audit.py,
                    providers.json, static/ (Vite build output — do not edit directly),
                    frontend/ (Vue 3 + Vite source — edit here, then npm run build),
                    mobile/ (read-only PWA at /mobile/, hand-written vanilla JS, no build —
                    edit in place; bump CACHE in sw.js when a shell file changes)
mcp-aggregator/     git submodule (server/) + backends.json (a template: ${PORT_VAR:-default}
                    placeholders that start.sh/restart.sh fill from .env into the untracked
                    backends.rendered.json the aggregator actually reads)
                    mqtt/opcua entries are stdio — aggregator spawns the fieldworks-adapters
                    mqtt-mcp/opcua-mcp binaries itself (cargo-installed, not vendored here)
topology.yaml       single source of truth: process units, fault modes, specialist scopes, alarm limits
enterprise.yaml     M10: regions -> sites (site_id, topology_file, chat_ui_url) — schema and
                    rules are fieldworks.enterprise's (spec Part V); read by
                    enterprise/plant_registry.py, not by any single plant's own process
enterprise/         M10 multi-plant layer — shared across every plant, not per-checkout:
                    plant_registry.py            which enterprise.yaml to read (ENTERPRISE_FILE);
                                                  loading/validation is fieldworks.enterprise.load —
                                                  a site missing a required field is an error,
                                                  never skipped (gh-83)
                    diagnose_plant_mcp/server.py MCPServer: diagnose_plant(site_id, query) +
                                                  get_plant_status(site_id) — thin HTTP client
                                                  of each plant's own chat-ui /api/chat and
                                                  /api/plant-status, no aggregator/MQTT/
                                                  InfluxDB access of its own
                    query_history_mcp/server.py  MCPServer: query_enterprise_history(...) —
                                                  federated read across every plant's own
                                                  audit-mcp (calls each plant's aggregator
                                                  directly; audit data doesn't need
                                                  diagnose_plant_mcp's stricter guarantee).
                                                  Fan-out is fieldworks.enterprise.federated_read:
                                                  plants that didn't answer come back under
                                                  "unavailable", never as an empty history
                    orchestrator/                Starlette app + Cascade-shaped loop; tools are
                                                  diagnose_plant + get_plant_status only. Prompt
                                                  is fieldworks.agents.build_enterprise_system;
                                                  sessions audited to orchestrator/audit.jsonl
                    start.sh/stop.sh/restart.sh  separate from each plant checkout's own —
                                                  run once, not per plant. start.sh runs
                                                  `fieldworks validate-enterprise` first (each
                                                  topology_file's facility.site_id must match)
data/               ladybugdb/, duckdb/, specialist-memory/ are gitignored (generated
                    state); knowledge-docs/ is committed source content — facility
                    docs ingested by memory-mcp's KnowledgeClient
```

## Key architecture decisions

**Don't relitigate these:**

- **paho-mqtt over aiomqtt**: `loop_start()` background thread is correct for a publisher. aiomqtt adds a layer with no benefit here.
- **MCP submodules**: never copy files from `mcp-aggregator/`. Update with `git submodule update --remote`.
- **mqtt-mcp/opcua-mcp connection**: the Rust adapters don't auto-connect at startup like the old Python ones did — `connect` is an explicit MCP tool call. `chat-ui/backend.py`'s `lifespan` fires `mqtt__connect` once in the background on startup (bounded retry, absorbs the aggregator/mosquitto startup race). `opcua__connect` is not called anywhere — nothing currently calls `opcua__*` tools (specialists are MQTT-only; see below).
- **topology.yaml is the source of truth** for equipment, fault modes, and specialist scope — in the fieldworks-core spec schema (list-based, explicit tag_bindings) since the M8 port. `simulator/topology.py` and `chat-ui/topology.py` are thin shims re-exporting the root `topology.py`, which delegates to `fieldworks.topology.load()`. Simulator-only generation mechanics (lo/hi/step/initial/flip, per-instance overrides) live in `simulator.yaml` instead — topology.yaml stays a clean, spec-compliant worked example (it's cited directly in the framework spec).
- **OPC-UA excluded from specialists**: MQTT and OPC-UA expose the same data; specialists use MQTT only.
- **Logging**: every service calls `setup_logging(__file__, "<name>")` from `fieldworks.service_logging` (fieldworks-core ≥ 1.2.0, so every service depends on fieldworks-core) — `<service>/logs/<name>.log`, 5 MB × 3, plus the console. `tests/test_service_logging.py` fails if a service sets up its own.
- **Named Docker volumes**: data survives `docker compose down`. Wipe with `docker compose down -v`.
- **Fault injection is per-instance** at runtime: `POST /fault?target=RawWater_01&mode=suction_starvation`; clear with `mode=normal`.
- **Setpoints**: `POST /setpoint` on `:8090` alongside `/fault`.
- **Tool result truncation**: results capped at 8,000 chars in conversation history to prevent InfluxDB payload explosion.
- **Current fault status is NOT injected into the system prompt** — the AI must discover faults through tool calls. This is intentional for demo quality.

## Multi-agent architecture

Single aggregator at :8100 (submodule pinned at mcp-aggregator v3.0.0: localhost-only bind, retries backends that miss startup, sends `tools/list_changed`; `mcp_client.py` clears its per-url tool cache on that notification and on reconnect). Tool isolation enforced by filtering the tool list in Python before each specialist API call — not separate aggregator instances.

| Specialist | Model | Units | Tools |
|---|---|---|---|
| Intake | Haiku | RawWater_01/02 | mqtt + influxdb |
| Treatment | Haiku | Clarifier_01, UV_01/02, Chlorine_01, Fluoride_01 | mqtt + influxdb |
| Distribution | Haiku | HighService_01/02, FinishedWater_01 | mqtt + influxdb |
| Historian | Haiku | (all, historical) | influxdb + memory (DuckDB) |
| Cascade (orchestrator) | Sonnet | — | control__* + audit__* |

Specialists run in parallel via `asyncio.gather()`. Always fan out to all 4 — no orchestrator dispatch step. Multi-agent mode is disabled until LadybugDB has a committed topology.

Each specialist is capped at `SPECIALIST_MAX_ROUNDS` (4) tool-calling rounds — an unbounded per-specialist loop was the actual cause behind every "slow"/"timeout" report, since `diagnose_plant`'s 240s per-plant timeout sits on top of 4 parallel specialists with no ceiling of their own. Hitting the cap forces the same `_ensure_findings()` fallback used when a specialist ends its turn without a FINDINGS block.

In multi-agent mode, a specialist's `Fault Detected`/`Anomaly Detected` FINDINGS recolor that unit's node on the topology graph (`chat-ui/frontend/src/stores/topology.ts`) — gated on multi-agent mode only, since single-agent has no per-equipment FINDINGS parsing and the enterprise region-proxy path forwards another plant's specialist ids under the same names.

## FINDINGS block

Every specialist ends with exactly:
```
FINDINGS:
Status: Normal | Anomaly Detected | Fault Detected
Confidence: 0.0–1.0
Key observations:
- ...
```
If the block is missing, `multi_agent_loop.py` makes a cheap follow-up call with assistant prefill `"FINDINGS:\nStatus:"` to force it. Do not remove this fallback.

**One parser, in the framework:** the FINDINGS/SUMMARY templates and the only parser for them are fieldworks-core's `fieldworks.agents.verdict` (spec Part III "Verdict Blocks", core ≥ 1.5.0). Core's `build_specialist_prompt()` ends with the FINDINGS instruction and `build_orchestrator_system()` carries the SUMMARY one, so nothing here appends either; the Historian's prompt is ours and adds `FINDINGS_INSTRUCTION` itself (`tests/test_phase8_chatui.py` checks each prompt carries its block exactly once). `chat-ui/verdict.py` keeps the host part: `annotate()` wraps every `/api/chat` stream and emits one `{"type": "verdict", kind, status, confidence, overview, points, block}` event as soon as a block is complete. The panels (`useVerdict`), `session_store.extract_status_single`, specialist status and `diagnose_plant_mcp` all read that instead of matching text — five separate regexes had drifted apart (gh-25). The enterprise orchestrator's SUMMARY template is the same core constant.

## Approval flow (control-mcp)

1. AI calls `propose_action(...)` → backend intercepts
2. Backend streams `action_proposed` SSE to frontend
3. Frontend shows approval dialog
4. Approve → `control.py` stamps a one-time execution grant (session + tool + exact args, hashed) → AI calls the execution tool → backend refuses it unless a matching grant is presented and consumed → logs to `action_events`
5. Deny → backend injects "operator denied: [action]" back to AI → AI responds → logs denial

**What a model is offered** is decided by MCP tool annotations (`control.requires_approval`, MCP spec defaults): a tool needs approval unless it declares `readOnlyHint=true` or `destructiveHint=false`. Only `control__set_setpoint`/`control__clear_fault` can be approved, so every other tool that needs approval (`influxdb__write_point`, anything unannotated) is filtered out of every model's tool list. Every `@mcp.tool` in this repo must pass `annotations=` (`tests/test_tool_policy.py` enforces it). The fieldworks-adapters binaries declare theirs from 1.0.5 on (fieldworks-adapters#15); an older mqtt-mcp/opcua-mcp declares none, so its reads disappear from models and `mcp_client` logs a reinstall warning. `write_tag` is also excluded at the aggregator in `backends.json`, as a second guard. This needs mcp-aggregator v2.0+, which forwards annotations — an older one makes every tool look unannotated, and `mcp_client` logs a warning.

Approval alone does not execute anything — the grant is what does, and it's bound to the exact target/attribute/value that were proposed; a drifted execution call (rounded value, different target) is refused, not silently coerced. `propose_action` interception, gated execution, plain tool calls, their audit records and UI events, and history truncation all live in `chat-ui/tool_dispatch.py` (`ToolCall`). Single-agent mode (`claude_loop.py`) and both Cascade paths in multi-agent mode (`multi_agent_loop._cascade_rounds`, used by the post-fan-out synthesis and by follow-up questions) dispatch through it, so a fix to the approval path lands once. Specialists don't: they're never offered control tools. `tests/test_approval_flow.py` runs every approval scenario through all three paths.

## Network exposure

`chat-ui/backend.py` and the simulator's control plane (`:8090`) bind to loopback (`BIND_HOST`, default `127.0.0.1`) — nothing off-host can reach the approval endpoint, control writes, or the audit log by default. Set `BIND_HOST=0.0.0.0` only to deliberately expose the app (e.g. to a phone on the same LAN); doing so requires `WATERWORKS_API_TOKEN` on every chat-ui route that changes state or returns operator content (`chat-ui/auth.py`) — a bearer header or `?token=` query param, checked with `secrets.compare_digest`. The rest stay open by review: `auth.py`'s docstring says which and why, and `tests/test_route_gates.py` fails for any new route that's neither gated nor on its reviewed open list. The desktop opens `/audit` and `/metrics` with `?token=`, since a new tab can't carry the header. Unset, the server generates one at startup and logs it. This is a demo-scope shared-secret gate, not a login system — see `chat-ui/auth.py`'s module docstring before extending it.

**Mobile PWA** (gh-6): open `http://<mac-lan-ip>:8080/mobile/?token=<WATERWORKS_API_TOKEN>` once on the phone; the page keeps the token in localStorage and strips it from the URL. An iOS homescreen install gets its own storage, so it asks for the token once more via a form. It reads `GET /api/reviews` (gated; `insights.list_pending`, straight from `insight_reviews`), `/api/events` (gated since gh-78, so the page's `EventSource` sends `?token=` and the desktop sends the bearer header; live alerts, which flow only while reactive mode is on; a queued review is broadcast as `insight_review_created`), and `GET /api/alerts/recent` (gated; `chat-ui/recent_alerts.py`, an in-memory buffer of the last 50 alarms plus proposals still awaiting approval, which `broadcast_alert` feeds, so a phone that slept or reloaded catches up; the desktop loads its `pending_actions` into the approval dialog each time its stream connects or reconnects, gh-81, and closes a dialog when another client or the timeout settles it). Read-only: nothing on the page approves actions or resolves reviews; it shows a proposal as "awaiting approval on the desktop" until its `action_decision`. With the enterprise layer running, a row of plant chips under the header (gh-79, from `/api/sites`) links to each other plant's own `/mobile/`: a full navigation, never a cross-origin call, with `chat_ui_url`'s `localhost` swapped for the host the phone used, as SiteNav does. Each plant is its own origin, so it asks for its own token the first time. In an iOS homescreen app, a link to another plant opens in an in-app Safari sheet, because the app is tied to one origin; add a homescreen icon per plant to keep each one full-screen.

**Web Push** (gh-80, `chat-ui/push.py`): the installed mobile page can be woken for a critical alarm, a control action awaiting approval (sent with a 300 s TTL, matching the approval timeout) and a newly queued review. `broadcast_alert()` passes every event to `push.notify()`, which picks those three, does nothing without subscribers, and sends from the default executor because `pywebpush` blocks. A subscription the push service reports gone (404/410) is dropped. Routes, all gated: `GET /api/push/key` (503 naming what to configure until `VAPID_SUBJECT` is set: `mailto:<address>` or a bare `https://<host>`, because py_vapid and Apple refuse a path), `POST /api/push/subscribe`, `POST /api/push/unsubscribe`. The VAPID key pair is generated on first use at `VAPID_KEY_PATH` (default `chat-ui/vapid_private.pem`, mode 600, gitignored), and subscriptions are kept in `metrics.db`'s `push_subscriptions` table. Push needs a secure context: over `http://<lan-ip>` the service worker never registers, and iOS (16.4+) also needs the homescreen install. Put Tailscale Serve in front of chat-ui. Enable MagicDNS and HTTPS certificates in the tailnet admin, then run `tailscale up` once and `tailscale serve --bg 8080`, and set `WATERWORKS_REQUIRE_TOKEN=1` in `.env`: Serve reaches chat-ui on loopback, which would otherwise switch the token gate off for the whole tailnet. On the iPhone, with the Tailscale app connected, open `https://<machine>.<tailnet>.ts.net/mobile/?token=…`, Add to Home Screen, open it from there and tap Enable notifications. Known limit: the plant chips link to each plant's `chat_ui_url` port over `http`, so under Serve another plant needs its own `tailscale serve --https=<port> <plant port>` before its chip works.

**Reactive alarms go out before their diagnosis.** Both tiers broadcast the alarm (`reactive_warning` / `reactive_critical`, `content: null`) as soon as Deadband escalates, then `reactive_warning_update` / `reactive_critical_update` with Cascade's text. Criticals used to wait for Cascade, which can block up to 5 minutes (`_ACTION_APPROVAL_TIMEOUT`) on a proposed action, so the most urgent alarms arrived last. `tests/test_mobile.py::test_critical_alarm_is_broadcast_before_cascade` pins the order.

## Audit log

`chat-ui/audit.jsonl` — AES-256-GCM per record, HMAC-SHA256 hash chain keyed under `AUDIT_KEY` (base64 32 bytes). Unset is allowed (plaintext, dev mode, logs a WARNING); set-but-invalid (bad base64, wrong length, `cryptography` not installed) raises at import rather than silently falling back to plaintext. `AUDIT_REQUIRE_ENCRYPTION=1` refuses to start without a valid key. The first record of every process is `audit_log_opened` naming the active mode. The enterprise orchestrator reuses this module with its own file, `enterprise/orchestrator/audit.jsonl` (`ENTERPRISE_AUDIT_LOG_PATH` overrides): it forces `AUDIT_LOG_PATH` before importing `audit`, so a root `.env` that points `AUDIT_LOG_PATH` at a plant's log can't redirect enterprise sessions into it (`tests/test_m10_orchestrator_audit.py`).

Rotate with `rotate_log()` (never `clear_log()`) — the new file's first record carries the archived file's final hash as its `prev`, so the chain spans the rotation; `python audit_verify.py <log> --prev-file <archive>` checks it end to end, or without `--prev-file` for a single file (record 1's non-empty `prev` is itself the tell that this isn't a from-scratch complete log). `verify()` also checks `seq` for gaps, catching a record deleted from the middle even if whoever edited the file forgot to re-chain it — deletions off the *end* of a file aren't detectable this way (nothing references what's missing); that needs an external anchor and is out of scope.

`action_events` (per-action compliance rows in `metrics.db`) has parity between the proposal and every later state: `log_action_proposed()` inserts a `pending`/`pending` row before the operator's answer is awaited (not after, which is what `claude_loop.py`/`multi_agent_loop.py` used to do — a restart mid-approval left the proposal with no record at all), `log_action_decision()` updates it once answered (a denial settles `outcome='not_executed'` immediately), and `log_action_outcome()` records the real execution result (`ok` / `failed: <error>`) once the grant from `control.py` is actually consumed. `session_store.recover_abandoned_actions()` runs at `backend.py` startup and sweeps any row still `pending` from a previous process — its in-memory `control.py` Future is gone and will never resolve. Each decided row records who decided as spec v0.3 requires (gh-82): `operator_id` plus `auth_method`, from `auth.approver()`. Neither value names a person, because nothing here authenticates one: `shared-token` when chat-ui is exposed (the approval proves someone held `WATERWORKS_API_TOKEN`), `local-console` on loopback (no token is checked; it proves access to the host), both with `auth_method='shared_credential'`. A pending, timed-out or `abandoned_restart` row names no one (NULL). `log_action_decision()` runs fieldworks-core's `check_approver()` before writing; the `action_decision` audit record and the granted execution's `tool_result` carry the same two fields. A pre-gh-82 database's `operator_id NOT NULL DEFAULT 'operator_01'` column is dropped on startup, placeholder values and all, and replaced. At startup `backend._log_trust_mode()` writes `trust_mode_configured`: always `SUPERVISED`, since the approval flow always intercepts, with topology.yaml's `facility.trust_mode` beside it as `configured_trust_mode` and a warning if it asks for anything else.

## Testing

```bash
scripts/verify.sh          # black, bandit, pytest; plus frontend checks if chat-ui/frontend changed vs main
scripts/verify.sh --all    # always include frontend (vue-tsc, oxlint, eslint, vitest)
```

Healthy output ends with `VERIFY OK` (pytest: ~470 passed in ~15s). It uses the root `.venv`, which holds every service's requirements the same way CI installs them. A bare `pytest` from a system Python fails at collection (`No module named 'anthropic'`). If a test fails, fix the code, not the test; never skip or delete a failing test.

Key fixtures in `tests/conftest.py`: fresh LadybugDB from `schema.cypher` via `tmp_path`, seeded simulator, DuckDB connection. MCP tool functions called directly — no SSE transport. Agent loop tests (full Claude API round-trips) are a separate slow suite; don't run with unit suite.

Topology-builder's inference tests live in fieldworks-core (M6), not in this repo — `topology-builder/tests/` was removed in the M8 port (a777299).

## Frontend development

The Vue 3 frontend lives in `chat-ui/frontend/`. The backend serves the built output from `chat-ui/static/`.

```bash
# Build for production (run from chat-ui/frontend/):
npm run build        # outputs to ../static; backend picks it up immediately

# Dev server with hot-reload (proxies /api/* to backend on :8080):
npm run dev          # http://localhost:5173

# Tests:
npm run test:unit    # Vitest, watch mode (verify.sh uses `vitest run`)
npm run type-check   # vue-tsc
```

Do not edit files in `chat-ui/static/` directly — they are overwritten on every build.

## Phase status

Phases 0–13 complete. Phase 12 replaced the vanilla HTML/JS frontend with a Vue 3 + Vite + Pinia app (topology graph, streaming panels, reactive alarms, multi-agent mode, approval flow). Phase 13: insight categories.

**M8 — fieldworks-core port (v2.0.0):** rebuilt as the framework's reference implementation. topology.yaml migrated to the fieldworks-core spec schema; chat-ui/simulator/memory-mcp/topology-builder now depend on fieldworks-core instead of containing their own copies of that logic. See the note at the top of this file.

**M9 / Phase 14 — knowledge memory / RAG (fieldworks-core v1.1.0):** `memory-mcp` now wraps `fieldworks.memory.KnowledgeClient` (DuckDB + VSS, local `fastembed` embeddings by default) alongside the existing graph/analytical clients. Facility docs (`.md`/`.txt`/`.pdf`) dropped into `data/knowledge-docs/` are ingested on every `memory-mcp` boot (content-hash change detection skips unchanged files) and exposed via the `memory__query_knowledge` tool, available to every specialist. Example docs (`pump-operating-limits.md`, `clarifier-uv-manual-excerpt.md`) ship in the repo so the demo has something to retrieve out of the box.

## What not to touch

- `simulator/simulator.py` main loop — stable, don't refactor without a reason
- `mcp-aggregator/server/` — this is a submodule; changes belong upstream
- `backends.json` lives in `mcp-aggregator/` (not the submodule `server/` directory). It's a template — set per-plant ports in `.env`, never by editing it

## Smoke-testing services touches real data by default — redirect paths first

`memory-mcp/server.py` (and any script importing it) defaults its DB paths to
real repo state: `LADYBUG_DB_PATH`, `DUCKDB_PATH`, `KNOWLEDGE_DUCKDB_PATH`,
`SPECIALIST_MEMORY_DIR`, `KNOWLEDGE_DOCS_DIR` all resolve to `../data/...`
relative to `memory-mcp/` — i.e. the actual `waterworks-ai/data/` directory,
not a throwaway path. Importing `server` module-level, or calling
`_maybe_seed_from_topology()` / `_maybe_ingest_knowledge_docs()` /
`AnalyticalClient.sync_loop()` directly, writes into that real data the
moment the module loads or the lifespan runs — there is no dry-run mode.

Before running `server.py` or importing it for any ad-hoc check, override
every path env var to a scratch directory first (e.g. `LADYBUG_DB_PATH`,
`DUCKDB_PATH`, `KNOWLEDGE_DUCKDB_PATH` set to paths under `/tmp` or a
scratchpad). Never `rm -rf` anything under `data/` as "cleanup" without
first confirming the paths involved are ones you pointed at yourself — the
static LadybugDB layer and the DuckDB analytical cache both self-heal
(reseed from `topology.yaml`, resync from InfluxDB), but LadybugDB's
*dynamic* layer — recorded `Incident`/`Observation`/`OperatorDecision` nodes
from real sessions — has no other source and does not come back.


<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:6cd5cc61 -->
## Beads Issue Tracker

This project uses **bd (beads)** for issue tracking. Run `bd prime` to see full workflow context and commands.

### Quick Reference

```bash
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work
bd close <id>         # Complete work
```

### Rules

- Use `bd` for ALL task tracking — do NOT use TodoWrite, TaskCreate, or markdown TODO lists
- Run `bd prime` for detailed command reference and session close protocol
- Use `bd remember` for persistent knowledge — do NOT use MEMORY.md files

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/SYNC_CONCEPTS.md for details and anti-patterns.

## Agent Context Profiles

The managed Beads block is task-tracking guidance, not permission to override repository, user, or orchestrator instructions.

- **Conservative (default)**: Use `bd` for task tracking. Do not run git commits, git pushes, or Dolt remote sync unless explicitly asked. At handoff, report changed files, validation, and suggested next commands.
- **Minimal**: Keep tool instruction files as pointers to `bd prime`; use the same conservative git policy unless active instructions say otherwise.
- **Team-maintainer**: Only when the repository explicitly opts in, agents may close beads, run quality gates, commit, and push as part of session close. A current "do not commit" or "do not push" instruction still wins.

## Session Completion

This protocol applies when ending a Beads implementation workflow. It is subordinate to explicit user, repository, and orchestrator instructions.

1. **File issues for remaining work** - Create beads for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **Handle git/sync by active profile**:
   ```bash
   # Conservative/minimal/default: report status and proposed commands; wait for approval.
   git status

   # Team-maintainer opt-in only, unless current instructions forbid it:
   git pull --rebase
   git push
   git status
   ```
5. **Hand off** - Summarize changes, validation, issue status, and any blocked sync/commit/push step

**Critical rules:**
- Explicit user or orchestrator instructions override this Beads block.
- Do not commit or push without clear authority from the active profile or the current user request.
- If a required sync or push is blocked, stop and report the exact command and error.
<!-- END BEADS INTEGRATION -->
