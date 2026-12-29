# Architecture overview

This is the 30,000-ft map of waterworks-ai: what each service does and how a
question travels from the operator to the plant and back. For *why* specific
decisions were made, see [`CLAUDE.md`](../CLAUDE.md#key-architecture-decisions)
— this document explains the shape of the system, CLAUDE.md explains the
reasoning behind the shape. For setup/run instructions and demo scripts, see
[`README.md`](../README.md).

waterworks-ai is the reference implementation of the
[Fieldworks](https://github.com/fieldworks-build) framework: an AI operator
for a simulated water treatment plant, built entirely on open protocols
(MQTT, OPC-UA) and open source components. Framework logic (topology
loading, specialist/orchestrator prompts, graph/analytical/memory clients)
lives in the `fieldworks-core` PyPI package; this repo is topology
config, thin MCP server wrappers, the chat-ui backend, and the frontend.

## Service map

```
┌─────────────────────────────────────────────────────────────────────┐
│ Physical layer                                                       │
│   simulator/  — simulated pumps/tanks/clarifiers, publishes over     │
│                 MQTT + OPC-UA, injects faults via HTTP (:8090)       │
└──────────────────┬───────────────────────────────┬──────────────────┘
                    │ MQTT (:1883)                  │ OPC-UA (:4840)
                    ▼                               ▼
┌───────────────────────────────┐   ┌────────────────────────────────┐
│ mqtt-influx-bridge             │   │ mqtt-mcp / opcua-mcp            │
│  Paho subscriber → batched     │   │  Rust fieldworks-adapters,      │
│  InfluxDB writes               │   │  spawned stdio by the           │
└──────────────┬─────────────────┘   │  aggregator (not vendored here) │
               ▼                     └───────────────┬─────────────────┘
┌───────────────────────────────┐                    │
│ InfluxDB (:8086) + Grafana     │                    │
└──────────────┬─────────────────┘                    │
               │                                       │
               ▼                                       ▼
        ┌──────────────────────────────────────────────────┐
        │ influxdb-mcp (:8003)      mcp-aggregator (:8100)   │
        │ audit-mcp (:8004)         — single MCP tool        │
        │ control-mcp (:8005)         gateway every caller    │
        │ memory-mcp (:8006)          talks to, backed by     │
        │ topology-builder (:8007)    backends.json           │
        └───────────────────────┬────────────────────────────┘
                                 │ MCP tools (mqtt__*, influxdb__*,
                                 │ control__*, audit__*, memory__*)
                                 ▼
        ┌────────────────────────────────────────────────────┐
        │ chat-ui backend (:8080)                              │
        │  claude_loop.py       single-agent diagnostic loop   │
        │  multi_agent_loop.py  specialist fan-out + Cascade   │
        │  reactive_loop.py     MQTT-driven background watch   │
        │  status_heartbeat.py  periodic per-plant status roll-up │
        │  control.py / audit.py   approval flow + encrypted log │
        └───────────────────────┬────────────────────────────┘
                                 │ SSE
                                 ▼
        ┌────────────────────────────────────────────────────┐
        │ chat-ui/frontend (Vue 3 + Pinia)                     │
        └────────────────────────────────────────────────────┘
```

Everything above is per-plant — an M10 multi-plant deployment runs a full
second copy of this stack with its own `.env`. The **enterprise layer**
(`enterprise/`) sits above every plant and never touches a plant's
aggregator, MQTT, or InfluxDB directly:

```
enterprise/orchestrator (:8020)  — Cascade-shaped loop, tools are
                                    diagnose_plant + get_plant_status only
        │
        ▼
enterprise/diagnose_plant_mcp (:8200)  — thin HTTP proxy: forwards to each
                                          plant's own chat-ui /api/chat and
                                          /api/plant-status. Holds no
                                          cross-plant credentials.
        │
        ▼
each plant's chat-ui (per plant_registry.py → enterprise.yaml)
```

The plant-agnostic half comes from fieldworks-core ≥ 1.4.0 (spec Part V):
`fieldworks.enterprise` loads and validates `enterprise.yaml` and runs
`query_history_mcp`'s fan-out (`federated_read`, which names every plant
that didn't answer); `fieldworks.agents` supplies the orchestrator's
prompt, tool descriptions and answer formatting. What stays here is
deployment code: the MCP servers, the HTTP transport to each plant, and the
orchestrator's agentic loop and model client — fieldworks-core takes no
model-provider dependency. The orchestrator writes its own audit log,
`enterprise/orchestrator/audit.jsonl`, never a plant's.

## Request lifecycle: a diagnostic question

1. **Operator asks a question** in the chat-ui frontend. The frontend opens
   an SSE stream to `chat-ui/backend.py`.
2. **Mode selection.** Single-agent mode runs `claude_loop.py` — one Claude
   instance with the full MQTT/InfluxDB/control/audit/memory tool list.
   Multi-agent mode (`multi_agent_loop.py`) fans out to 4 parallel Haiku
   specialists (Intake, Treatment, Distribution, Historian), each scoped to
   its own process-area tools by prefix filtering — not separate aggregator
   instances or processes.
3. **Specialists call MCP tools** through `mcp_client.py`, which always
   talks to the single `mcp-aggregator` (:8100). The aggregator is the only
   thing that knows how each backend in `backends.json` is actually reached
   (stdio subprocess for `mqtt`/`opcua`, SSE URL for everything else).
   It retries a backend that misses startup and sends `tools/list_changed`
   when that backend's tools arrive; `mcp_client.py` drops its cached tool
   list for that aggregator on the notification and re-lists on next use.
4. **Each specialist ends with a `FINDINGS:` block** (status, confidence,
   affected units, observations). If the model doesn't produce one — either it ends its
   turn without one, or it hits `SPECIALIST_MAX_ROUNDS` (4) of tool calls
   first — `_ensure_findings()` forces a cheap follow-up call to extract it.
   This is what keeps one slow specialist from stalling the whole plant's
   answer indefinitely.
5. **Cascade (Sonnet) synthesizes** the specialist findings into one answer,
   leading with a `SUMMARY:` block. Cascade has its own tools:
   `control__*` and `audit__*` — the only agent in the system that can
   propose a control action or query the audit trail.
   A **follow-up question** skips the fan-out and goes to Cascade alone. On
   those turns it also gets `mqtt__scan` and `influxdb__query`, capped at
   `FOLLOW_UP_MAX_READS` (4) calls. A verdict in the answer reaches the panel
   and the session record only if a scan on that turn returned a value the
   plant had just published (`stale: false`). Otherwise `verdict.annotate()`
   holds it back and the last status stands.
   **Old readings.** A broker keeps the last message on every topic, so a dead
   sensor still has a value. mqtt-mcp marks that copy `stale: true`, and spec
   Part III says what agents do with it: never call it current or base a status
   on it. A unit with no live reading is `Anomaly Detected` with Confidence 0.3
   or lower. The rule and the notes come from fieldworks-core: its prompts carry
   the rule, and one `LiveSignals` per question names the affected units beside
   each specialist's tool results and in Cascade's input. The session record
   then takes Cascade's status, not the worst finding. `LiveSignals` matches
   topics to `tag_bindings` exactly, so `topology.load()` puts this plant's
   `PLANT_TOPIC_ROOT` in them. The bridge skips retained messages, because
   InfluxDB would stamp them with the time they arrived.
6. **If Cascade proposes a control action** (`control__propose_action`), the
   backend intercepts the call before it reaches the aggregator, streams an
   `action_proposed` event to the frontend, and blocks on a `Future`
   (`control.py`) until the operator approves or denies via
   `/api/action/respond`. Approval stamps a one-time execution grant; the
   execution call Cascade then makes runs only if it presents and consumes
   a matching grant (see [Approval flow and grants](#approval-flow-and-grants)).
   Both outcomes are logged to `action_events` with equal detail — a denial
   has the same audit shape as an approval.
7. **Every tool call and result** is written to `chat-ui/audit.jsonl`
   (AES-256-GCM per record and an HMAC-SHA256 hash chain keyed under
   `AUDIT_KEY`, if set; see [Audit log](#audit-log-and-action_events)) and to
   `metrics.db` (session summaries, per-turn token/latency metrics,
   per-plant status rollups). `audit-mcp` reads the same `metrics.db` to
   answer `list_incidents`/`query_history`/etc.
   A session summary lists unit IDs: `equipment` has every unit the session
   read, and `affected_units` the ones its findings are about
   (`chat-ui/session_units.py`; spec Part III, the incident record). It is NULL
   if no finding named any, which isn't proof of health. Rows from before
   v3.11.0 hold names and stay as they are; audit-mcp matches either and
   answers with names.
8. **Findings that matter beyond one session** are written to
   `memory-mcp`: a diagnosed incident becomes a LadybugDB `Incident` node
   (`memory__record_incident`) on each unit its FINDINGS block lists as
   affected (`Affected units`, core 1.13.0). The text isn't searched for
   names, because it also names the healthy units. The Historian reads them
   back with `memory__get_equipment_history`.
9. **What an operator saves for a specialist** (an "Operator note" insight,
   `insights.py`) goes to that specialist's memory file, and into its system
   prompt from the next session on. Only operators write there (spec Part IV):
   findings aren't added, and `control.offered_to_models()` keeps
   `memory__append_specialist_memory` from every model. The prompt gets the
   newest entries up to 12,000 characters (`specialist_memory.py`), and the
   log says when older ones are left out. The incident history and these
   files are the only learning across sessions; there is no fine-tuning or RL.

## Always-on layers (no operator question required)

- **`monitor.py`** tracks MQTT readings against topology-declared normal
  ranges continuously from chat-ui boot — cheap, no LLM calls, no
  dependency on reactive mode being enabled. It judges live readings only:
  it ignores values the broker retained, ends a violation when its signal
  goes silent (`SIGNAL_SILENT_AFTER`), and reports at least
  `Anomaly Detected` while a unit sends nothing at all. A silent unit
  triggers the heartbeat's check, not a reactive event.
- **`reactive_loop.py`** (opt-in via `REACTIVE_ENABLED`) escalates threshold
  breaches monitor.py detects to a cheap Deadband (Haiku) triage step, which
  can escalate further to a scoped Cascade diagnosis of just the affected
  process area.
- **`status_heartbeat.py`** periodically runs a full but concise multi-agent
  diagnosis and caches the result (`session_store.upsert_plant_status`) so
  enterprise-level "what's the status" questions can read a DB row instead
  of triggering a live diagnosis. It triggers a real check when
  `monitor.py`'s cheap signal changes, or unconditionally every
  `STATUS_HEARTBEAT_MAX_STALE_TICKS` ticks as a backstop — `monitor.py` only
  sees numeric excursions, not discrete equipment state, so it can't be
  trusted alone to decide "nothing changed."

## Approval flow and grants

1. The model calls `control__propose_action(...)`; the backend intercepts it
   before it reaches the aggregator.
2. The backend streams `action_proposed` over SSE; the frontend shows the
   approval dialog.
3. **Approve:** `control.py` stamps a one-time execution grant (session +
   tool + exact args, hashed). The model then calls the execution tool, and
   the backend refuses it unless a matching grant is presented and consumed.
   The result is logged to `action_events`.
4. **Deny:** the backend injects "operator denied: [action]" back to the
   model, which responds; the denial is logged with the same shape.

Approval alone executes nothing — the grant does, and it is bound to the
exact target/attribute/value proposed. A drifted execution call (rounded
value, different target) is refused, not silently coerced.

This is the `SUPERVISED` flow. In `ADVISORY` a proposal is only recorded and
shown; see **Trust mode** under
[Audit log and action_events](#audit-log-and-action_events).

**What a model is offered** is decided by MCP tool annotations
(`control.requires_approval`, MCP spec defaults): a tool needs approval
unless it declares `readOnlyHint=true` or `destructiveHint=false`. Only
`control__set_setpoint` and `control__clear_fault` can be approved, so every
other tool that needs approval (`influxdb__write_point`, anything
unannotated) is filtered out of every model's tool list. The
fieldworks-adapters binaries declare annotations from 1.0.5 on
(fieldworks-adapters#15); an older mqtt-mcp/opcua-mcp declares none, so its
reads disappear from models and `mcp_client` logs a reinstall warning.
mcp-aggregator v2.0+ forwards annotations; an older one makes every tool look
unannotated, and `mcp_client` logs a warning. `write_tag` is also excluded at
the aggregator in `backends.json`, as a second guard.

**One dispatch path.** `chat-ui/tool_dispatch.py` (`ToolCall`) holds
`propose_action` interception, gated execution, plain tool calls, their audit
records and UI events, and history truncation. Single-agent mode
(`claude_loop.py`, or `openai_loop.py` for local models) and both Cascade paths in multi-agent mode
(`multi_agent_loop._cascade_rounds`, used by the post-fan-out synthesis and
by follow-up questions) dispatch through it, so a fix to the approval path
lands once. Specialists don't: they are never offered control tools.
`tests/test_approval_flow.py` runs every approval scenario through all four
paths, and fails if `backend._LOOP_MODULES` gets a loop it doesn't cover.

**Network exposure.** chat-ui and the simulator's control plane (`:8090`)
bind to loopback (`BIND_HOST`, default `127.0.0.1`), so nothing off-host can
reach the approval endpoint, control writes or the audit log by default.
Exposing chat-ui requires `WATERWORKS_API_TOKEN` on every route that changes
state or returns operator content (`chat-ui/auth.py`): a bearer header or
`?token=` query param, compared with `secrets.compare_digest`. The other
routes stay open by review; `auth.py`'s docstring says which and why, and
`tests/test_route_gates.py` fails for any new route that is neither gated nor
on the reviewed open list. `index()` embeds the token in the desktop page
only for a request that presented it; the page keeps it in localStorage,
strips it from the address bar (`lib/api.ts`), and shows a form when a call
comes back 401. The desktop opens `/audit` and `/metrics` with
`?token=`, since a new tab can't carry the header. If the token is unset, the
server generates one at startup and logs it. This is a demo-scope
shared-secret gate, not a login system.

**Reactive alarms go out before their diagnosis.** Both tiers broadcast the
alarm (`reactive_warning` / `reactive_critical`, `content: null`) as soon as
Deadband escalates, then `reactive_warning_update` /
`reactive_critical_update` with Cascade's text. Criticals used to wait for
Cascade, which can block up to 5 minutes (`_ACTION_APPROVAL_TIMEOUT`) on a
proposed action, so the most urgent alarms arrived last.
`tests/test_mobile.py::test_critical_alarm_is_broadcast_before_cascade` pins
the order.

## Audit log and action_events

**`chat-ui/audit.jsonl`**: AES-256-GCM per record, HMAC-SHA256 hash chain
keyed under `AUDIT_KEY` (base64, 32 bytes). Unset is allowed (plaintext, dev
mode, logs a WARNING). Set but invalid (bad base64, wrong length,
`cryptography` not installed) raises at import rather than falling back to
plaintext. `AUDIT_REQUIRE_ENCRYPTION=1` refuses to start without a valid key.
The first record of every process is `audit_log_opened`, naming the active
mode.

The enterprise orchestrator reuses the module with its own file,
`enterprise/orchestrator/audit.jsonl` (`ENTERPRISE_AUDIT_LOG_PATH`
overrides). It forces `AUDIT_LOG_PATH` before importing `audit`, so a root
`.env` that points `AUDIT_LOG_PATH` at a plant's log can't redirect
enterprise sessions into it (`tests/test_m10_orchestrator_audit.py`).

**Rotation.** `rotate_log()` (never `clear_log()`) starts a new file whose
first record carries the archived file's final hash as its `prev`, so the
chain spans the rotation. `python audit_verify.py <log> --prev-file
<archive>` checks it end to end; without `--prev-file` it checks a single
file (record 1's non-empty `prev` shows it isn't a from-scratch log).
`verify()` also checks `seq` for gaps, catching a record deleted from the
middle even if the editor re-chained the file. Deletions off the *end* of a
file aren't detectable this way, since nothing references what's missing;
that needs an external anchor and is out of scope.

`log()` rotates by itself once the file reaches `AUDIT_MAX_BYTES` (default
50 MB; `0` turns it off). The new file's `log_rotated` record names its
`trigger`: `size`, or `operator` for the clear button. `/api/audit` and the
audit page show the last 500 records and continue into the archive after a
size rotation, but not after an operator's clear. "Download JSONL" is the
live file only; archives stay beside it, and nothing deletes them.

**`action_events`** (per-action compliance rows in `metrics.db`) has parity
between the proposal and every later state:

- `log_action_proposed()` inserts a `pending`/`pending` row *before* the
  operator's answer is awaited. (The loops used to insert it after, so a
  restart mid-approval left no record of the proposal.)
- `log_action_decision()` updates it once answered; a denial settles
  `outcome='not_executed'` immediately.
- `log_action_outcome()` records the real execution result (`ok` /
  `failed: <error>`) once the grant from `control.py` is consumed.
- `session_store.recover_abandoned_actions()` runs at `backend.py` startup
  and sweeps any row still `pending` from a previous process, whose
  in-memory `control.py` Future is gone and will never resolve.

**Who decided** (spec v0.3, gh-82): each decided row records `operator_id`
and `auth_method` from `auth.approver()`. Neither names a person, because
nothing here authenticates one: `shared-token` when chat-ui is exposed (the
approval proves someone held `WATERWORKS_API_TOKEN`), `local-console` on
loopback (no token is checked; it proves access to the host), both with
`auth_method='shared_credential'`. A pending, timed-out or
`abandoned_restart` row names no one (NULL). `log_action_decision()` runs
fieldworks-core's `check_approver()` before writing; the `action_decision`
audit record and the granted execution's `tool_result` carry the same two
fields. A pre-gh-82 database's `operator_id NOT NULL DEFAULT 'operator_01'`
column is dropped on startup, placeholder values and all, and replaced.

**Trust mode** (gh-148). `chat-ui/trust.py` reads topology.yaml's
`facility.trust_mode` once, at import. `SUPERVISED` and `ADVISORY` are honored;
`COLLABORATIVE` and `AUTONOMOUS` run as `SUPERVISED`. At startup
`backend._log_trust_mode()` writes `trust_mode_configured` with the mode in
force and the configured one, and warns if they differ. `/api/site` returns
both, for the desktop header and the mobile page.

`ToolCall._propose()` asks fieldworks-core's `resolve_disposition()` what to do
with a proposal. In `ADVISORY` it doesn't wait: the row is settled at once as
`recommended` / `not_executed`, with `operator_id='trust-mode:advisory'`, and an
`action_recommended` event shows it without an approve button. Three separate
guards stop a write in that mode: `control.offered_to_models()` leaves out the
execution tools, `control.resolve()` makes no grant, and `_execute_if_granted()`
refuses. `tests/test_trust_mode.py` tests each with the other two off.

core's `PendingActionRegistry` isn't used. It registers only inside a running
event loop and keeps an entry after the client disconnects, so the waiting list
stays in `control.py` beside the grants.

## Multi-plant (M10)

**Ports and checkouts.** Every port except the enterprise layer's is
per-plant: a second plant runs a full second checkout whose `.env` overrides
each one. The enterprise layer (`enterprise/`) runs once, with its own
`start.sh`/`stop.sh`/`restart.sh`. Its `start.sh` runs
`fieldworks validate-enterprise` first, which checks that each
`topology_file`'s `facility.site_id` matches its `enterprise.yaml` entry.

**Registry.** `enterprise.yaml` lists regions → sites (`site_id`,
`topology_file`, `chat_ui_url`); the schema and rules are
`fieldworks.enterprise`'s (spec Part V). `enterprise/plant_registry.py`
chooses which file to read (`ENTERPRISE_FILE`); loading and validation are
`fieldworks.enterprise.load`, and a site missing a required field is an
error, never skipped (gh-83).

**History.** `query_history_mcp` reads every plant's own audit-mcp by calling
each plant's aggregator directly — audit data doesn't need
`diagnose_plant_mcp`'s stricter no-direct-access guarantee. The fan-out is
`fieldworks.enterprise.federated_read`: plants that didn't answer come back
under `"unavailable"`, never as an empty history.

**SiteNav.** `chat-ui/backend.py` exposes `GET /api/site` (this plant's
`SITE_ID`/`SITE_NAME`/`REGION_NAME`) and `GET /api/sites`, a server-side
proxy of the orchestrator's `/api/sites`, so the orchestrator URL stays
backend config rather than a second CORS surface. `SiteNav.vue` seeds
`stores/ui.ts`'s `activeSite`/`activeRegion` from these and lists the real
sites. **Switching sites is a full browser navigation** to the target plant's
own `chat_ui_url`, not an in-app API repoint, so no CORS opens between plant
origins on a system with an actuation path (`control-mcp`'s `set_setpoint`).
Only this plant's own area-status dots are real (from `stores/topology.ts`);
other plants show none, since no live cross-plant health fetch exists. Live
in-app switching (the CORS-based version) is deferred: smslavin/waterworks-ai#7.

**Fast status path.** `status_heartbeat.py` (see
[Always-on layers](#always-on-layers-no-operator-question-required)) caches
its diagnosis via `session_store.upsert_plant_status()`, served as
`GET /api/plant-status` and proxied to the orchestrator as
`diagnose_plant_mcp`'s `get_plant_status(site_id)`. The orchestrator uses it
for overview and status questions and reaches for the slow live
`diagnose_plant` only to drill down: measured live at 28 s against 1–5+ min
for an "overall status across the enterprise" question. `status_level` is
always parsed from the cached narrative, never from `monitor.py`'s threshold
check, which sees only numeric excursions (live testing showed it disagree
with a real diagnosis). The threshold check only decides *when* to pay for a
real check; `STATUS_HEARTBEAT_MAX_STALE_TICKS` (default 4 × 15 min = 1 h) is
the backstop for what it can't see.

## Knowledge documents (RAG)

`memory-mcp` wraps `fieldworks.memory.KnowledgeClient` (DuckDB + VSS, local
`fastembed` embeddings by default) beside the graph and analytical clients.
Facility docs (`.md`/`.txt`/`.pdf`) in `data/knowledge-docs/` are ingested on
every `memory-mcp` boot (content-hash change detection skips unchanged files)
and exposed as `memory__query_knowledge` to every specialist. The example
docs that ship in the repo give the demo something to retrieve out of the box.

## Topology as source of truth

`topology.yaml` (fieldworks-core spec schema) declares process areas,
equipment instances, fault modes, alarm limits, and specialist scope. It is
loaded once via `fieldworks.topology.load()` and drives: which specialists
exist and what units they own (`multi_agent_loop._build_specialists`),
simulator generation ranges (paired with `simulator.yaml` for
simulator-only mechanics), and topology-builder's LadybugDB seeding.
`topology-builder/` exists to *build* a topology.yaml from live MQTT/OPC-UA
discovery for a real (non-simulated) plant — its crawler
(`discovery.py`) talks to MQTT/OPC-UA directly rather than through the
aggregator, since discovery has to work before any topology-derived tool
scoping exists.

## Where the framework ends and this repo begins

Anything that would need to change to diagnose a *different* plant with a
*different* topology.yaml is framework code and lives in `fieldworks-core`,
not here (see the note at the top of `CLAUDE.md`). What's left in this repo
is: `topology.yaml`/`simulator.yaml` as this plant's specific configuration,
MCP server wrappers that expose that plant's tools, the Starlette backend
that orchestrates a conversation, and the Vue 3 frontend. When adding a
feature, that's the question worth asking first: does this belong to *any*
Fieldworks plant, or specifically to this one?
