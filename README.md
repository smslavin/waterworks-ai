
# WaterWorks AI

[![Tests](https://github.com/smslavin/waterworks-ai/actions/workflows/test.yml/badge.svg)](https://github.com/smslavin/waterworks-ai/actions/workflows/test.yml)
[![Release](https://github.com/smslavin/waterworks-ai/actions/workflows/release.yml/badge.svg)](https://github.com/smslavin/waterworks-ai/actions/workflows/release.yml)
[![Dependency vulnerabilities](https://github.com/smslavin/waterworks-ai/actions/workflows/osv-scanner.yml/badge.svg)](https://github.com/smslavin/waterworks-ai/actions/workflows/osv-scanner.yml)
![Python](https://img.shields.io/badge/python-3.11+-3776ab?logo=python&logoColor=white)
![MQTT](https://img.shields.io/badge/MQTT-Mosquitto-660066?logo=eclipsemosquitto&logoColor=white)
![InfluxDB](https://img.shields.io/badge/InfluxDB-2.x-22ADF6?logo=influxdb&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-brightgreen)


<img src="chat-ui/static/icon-light.png" alt="WaterWorks AI" width="95" align="left" hspace="10">
Open source demonstration of natural language industrial process diagnostics. A simulated water treatment plant publishes live sensor data over MQTT and OPC-UA. An AI assistant reads that data through MCP tool calls, diagnoses process conditions in plain English, proposes control actions for operator approval, and maintains a compliance-grade audit trail.

Everything in this stack is open source. No proprietary historians, SCADA platforms or cloud connectors required.

<br clear="left">

---

## Contents

- [Why this exists](#why-this-exists)
- [Screenshots](#screenshots)
- [How it works](#how-it-works)
- [Prerequisites](#prerequisites)
- [Quick start](#quick-start)
- [Windows quick start](#windows-quick-start)
- [Process units](#process-units)
- [Fault injection](#fault-injection)
- [Audit and control](#audit-and-control)
- [Demo sequence](#demo-sequence)
- [Dashboards](#dashboards)
- [Context management](#context-management)
- [Multi-agent diagnostic mode](#multi-agent-diagnostic-mode)
- [Reactive alarms](#reactive-alarms)
- [Mobile page](#mobile-page)
- [Enterprise / multi-plant mode](#enterprise--multi-plant-mode)
- [Agent memory](#agent-memory)
- [Configuration](#configuration)
- [Project layout](#project-layout)
- [Extending](#extending)

---

## Why this exists

Exploring natural language interfaces for industrial systems raises a practical problem. Most demonstrations require proprietary SCADA licenses, historian software or cloud connectors to reproduce. The architecture and reasoning patterns are interesting. The access requirements get in the way of evaluating them.

This stack uses only open source components. MQTT, OPC-UA, InfluxDB, Grafana, Python. Clone it, run it, see exactly how every layer works.

The fault injection engine makes diagnostic quality verifiable rather than claimed. Inject a known fault, ask the AI what's happening, evaluate the reasoning yourself. The AI doesn't know what was injected. It reads live sensor data, cross-references historical trends and tells you what it found.

The control layer shows what it looks like to give an AI agent write access to a process system with a human in the loop. The AI proposes an action, the operator approves or denies, and both outcomes are recorded with equal fidelity — denial is not a second-class event.

The water treatment plant is a starting point. The architecture transfers to any industrial system with MQTT or OPC-UA data sources.

---

## Screenshots

**Plant topology graph**
![Topology graph](docs/images/Screenshot_01.png)
*The UI is a live topology graph. Click any node to diagnose that unit,
a column label for a process-area summary, or the plant name in the
breadcrumb for a whole-plant overview.*

**Whole-plant summary**
![Plant summary](docs/images/Screenshot_02.png)
*Clicking the plant name in the status bar breadcrumb fires a full-plant
diagnostic query. The AI checks all process areas, reports current status,
and flags any anomalies across the site.*

**Fault injection**
![Fault injection flyout](docs/images/Screenshot_05.png)
*Fault injection flyout. Select any instance and apply a fault mode — suction
starvation, cavitation, lamp failure, dosing blockage and more. Faults are
applied at runtime with no simulator restart.*

**Node diagnosis**
![Node panel](docs/images/Screenshot_06.png)
*Completed single-agent diagnosis on a process node. The AI reads live
MQTT values and InfluxDB history, identifies the condition without being
told where to look, and returns a structured verdict with confidence.*

**Active alarm**
![Alarm strip](docs/images/Screenshot_alarm.png)
*Alarm strip fires when the simulator publishes a value outside the limits
defined in `topology.yaml`. Clicking the alarm jumps directly to the
affected node's diagnosis panel.*

**Multi-agent analysis**
![Multi-agent mode](docs/images/Screenshot_07.png)
*Multi-agent mode fans out to four specialist Haiku agents in parallel.
Chips update in real time and colour-code to Normal / Anomaly / Fault when
each specialist completes. The orchestrator synthesises all four findings.*

**Operator approval**
![Approval dialog](docs/images/Screenshot_08.png)
*When the AI proposes a control action, an approval dialog shows the action,
rationale, and target setpoint. Approve or deny — both outcomes are recorded
with equal fidelity in the compliance-grade audit log.*

**Process monitoring dashboard**
![Process dashboard](docs/images/Screenshot_03.png)
*Grafana process dashboard with fault injection annotations. Red dashed
lines mark fault events across all panels simultaneously.*

**AI session observability**
![AI metrics](docs/images/Screenshot_04.png)
*AI session telemetry alongside fault events. Tool call count and latency
spike at fault injection timestamps.*

---

## How it works

```
Browser Chat UI
    │
    ▼
Claude API or Ollama
    │
    ▼
MCP Aggregator  :8100
    ├── mqtt-mcp      (stdio subprocess) ──► Mosquitto MQTT broker  :1883
    ├── opcua-mcp     (stdio subprocess) ──► OPC-UA server (in simulator)
    ├── influxdb-mcp  :8003 ──► InfluxDB  :8086
    ├── audit-mcp     :8004 ──► metrics.db  (session_summaries, action_events)
    ├── control-mcp   :8005 ──► Simulator  :8090  (/fault, /setpoint)
    └── memory-mcp    :8006 ──► LadybugDB (graph) + DuckDB (analytical + knowledge/RAG)
                                    │       + data/specialist-memory/ (per-agent files)
                                    │       + data/knowledge-docs/ (facility docs, ingested for RAG)
                                    │       (thin wrapper over the fieldworks-core framework)
                                    ▲
Simulator ──────────────────────────┤  publishes to MQTT + OPC-UA simultaneously
                                    │
MQTT → InfluxDB bridge ─────────────┘  subscribes Plant/WTP/# → writes wtp_process
  Chat backend also writes ai_metrics to InfluxDB per turn
```

The simulator runs a configurable fault injection engine. Inject a fault mid-session and ask the AI to diagnose it. It reads live values, correlates anomalies across instruments and explains what it sees. If a corrective action is warranted, it proposes one through the operator approval gate before making any change.

This is the single-plant view. For the full picture — multi-agent fan-out, reactive alarms, memory, and the multi-plant enterprise layer — see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Prerequisites

- **Docker Desktop** — runs Mosquitto, InfluxDB, and Grafana
- **Git with submodule support** — `git clone --recurse-submodules` is required
- **Python 3.11+** — most components are Python
- **Node.js 20+** — for the Vue 3 frontend (`brew install node` or [nodejs.org](https://nodejs.org))
- **[uv](https://docs.astral.sh/uv/)** — fast Python package manager (`brew install uv` or `pip install uv`)
- **Rust/cargo** — for the MQTT/OPC-UA adapters ([fieldworks-adapters](https://github.com/fieldworks-build/fieldworks-adapters), Rust binaries). Install via [rustup](https://rustup.rs), then:
  ```bash
  cargo install mqtt-mcp
  cargo install opcua-mcp
  ```
  Make sure `~/.cargo/bin` is on your `PATH` (rustup adds this automatically; Homebrew-installed Rust may not — `cargo install` warns if it's missing). The aggregator spawns these as subprocesses by name, so they need to resolve on `PATH`. mqtt-mcp 1.1.0 and opcua-mcp 1.2.0 or later are required. An older opcua-mcp reads only the first 1000 tags of a folder, and topology discovery reports that folder as incomplete. Adapters before 1.1.0 don't say which readings are old, so chat-ui shows every unit as "No live reading" and logs a warning. Before 1.0.8, agents can also take a dead sensor's last value as current. Re-run the same commands to upgrade, one crate per command (`cargo install mqtt-mcp opcua-mcp` sometimes upgrades only the first), and check the result with `cargo install --list`.
- **Anthropic API key** — or a local [Ollama](https://ollama.com) installation
- Each service depends on [fieldworks-core](https://pypi.org/project/fieldworks-core/) (`pip install fieldworks-core`), pulled in automatically via `requirements.txt`

---

## Quick start

```bash
git clone --recurse-submodules https://github.com/smslavin/waterworks-ai
cd waterworks-ai
cp .env.example .env
# edit .env: set ANTHROPIC_API_KEY

# Optional but recommended: enable audit log encryption
# Generate a 32-byte key and add it to .env as AUDIT_KEY:
python3 -c "import os, base64; print('AUDIT_KEY=' + base64.b64encode(os.urandom(32)).decode())" >> .env
```

**One-time setup** — create virtualenvs and install frontend dependencies:

```bash
cargo install mqtt-mcp
cargo install opcua-mcp
(cd simulator              && uv venv && uv pip install -r requirements.txt)
(cd influxdb-mcp           && uv venv && uv pip install -r requirements.txt)
(cd audit-mcp              && uv venv && uv pip install -r requirements.txt)
(cd control-mcp            && uv venv && uv pip install -r requirements.txt)
(cd memory-mcp             && uv venv && uv pip install -r requirements.txt)
(cd topology-builder       && uv venv && uv pip install -r requirements.txt)
(cd mcp-aggregator/server  && uv venv && uv pip install -r requirements.txt)
(cd chat-ui                && uv venv && uv pip install -r requirements.txt)
(cd mqtt-influx-bridge     && uv venv && uv pip install -r requirements.txt)
(cd chat-ui/frontend       && npm install)
```

**Start everything:**

```bash
./start.sh
```

This starts Docker infrastructure and all ten services in the background. Logs go to `logs/<service>.log`. Press **Ctrl-C** to stop everything.

```bash
./stop.sh   # stop without Ctrl-C (e.g. after detaching the terminal)
```

Open **http://localhost:8080** in a browser.

Open **dashboard.html** in a browser for an architecture overview and quick-start prompts.

**Frontend development** (hot-reload at :5173):

```bash
cd chat-ui/frontend && npm run dev
```

The Vite dev server proxies `/api/*` to the backend on `:8080`. To build for production (output goes to `chat-ui/static/`, picked up by the backend immediately):

```bash
cd chat-ui/frontend && npm run build
```

---

## Windows quick start

`start.sh` requires bash. On Windows, use the PowerShell equivalents below, or install all services as Windows services (see further down).

**Create virtualenvs and install frontend dependencies** — run from the repo root in PowerShell:

```powershell
cargo install mqtt-mcp
cargo install opcua-mcp
foreach ($dir in @("simulator", "influxdb-mcp", "audit-mcp", "control-mcp", "memory-mcp", "topology-builder", "mcp-aggregator/server", "chat-ui", "mqtt-influx-bridge")) {
    Push-Location $dir; uv venv; uv pip install -r requirements.txt; Pop-Location
}
Push-Location chat-ui/frontend; npm install; Pop-Location
```

**Start services** — open nine PowerShell terminals and run each in order:

```powershell
# 1 — Infrastructure
docker compose up -d

# 2 — Simulator
cd simulator; .venv\Scripts\python simulator.py

# 3 — InfluxDB MCP server
cd influxdb-mcp; .venv\Scripts\python server.py

# 4 — Audit MCP server
cd audit-mcp; .venv\Scripts\python server.py

# 5 — Control MCP server
cd control-mcp; .venv\Scripts\python server.py

# 6 — Memory MCP server
cd memory-mcp; .venv\Scripts\python server.py

# 7 — MCP Aggregator (spawns mqtt-mcp/opcua-mcp itself, via backends.json)
cd mcp-aggregator\server; $env:BACKENDS_FILE = "..\..\windows\backends.windows.json"; .venv\Scripts\python server.py

# 8 — MQTT → InfluxDB bridge
cd mqtt-influx-bridge; .venv\Scripts\python bridge.py

# 9 — Chat UI
cd chat-ui; .venv\Scripts\python backend.py
```

The `curl` commands in the fault injection section work as-is in PowerShell 7+ and Windows 10+. If `curl` resolves to `Invoke-WebRequest` instead, use `curl.exe` explicitly.

**Running as Windows services (server deployments)**

For a Windows Server VM, use [NSSM](https://nssm.cc/download) to run each component as a Windows service instead of keeping terminals open. After creating venvs and configuring `.env`:

```powershell
# Run as Administrator
.\windows\install-services.ps1
```

This installs all nine components as auto-start Windows services with timestamped log rotation to `C:\logs\waterworks\`. Ports are pre-offset to coexist with graccess-mcp on the same host — adjust the port variables at the top of the script if running standalone. (mqtt-mcp/opcua-mcp aren't separate services — install them once via `cargo install`, see Prerequisites.)

The script shares an existing MQTT broker rather than running a second Mosquitto instance. If no broker is running, install [Mosquitto for Windows](https://mosquitto.org/download/) first — it installs as a Windows service automatically. InfluxDB and Grafana must also be installed natively (links in the script header). After the first manual start sequence (printed by the script), all services restart automatically at boot and on failure.

The aggregator listens on `127.0.0.1` only, which is all chat-ui needs. To reach it from another machine (e.g. Claude Desktop on a laptop), add `AGGREGATOR_BIND_HOST=0.0.0.0` and `AGGREGATOR_AUTH_TOKEN=<long random string>` to the aggregator service's environment; it refuses a non-loopback bind without a token, and every client must then send `Authorization: Bearer <token>`.

To remove: `.\windows\uninstall-services.ps1`

---

## Process units

The simulator models a municipal water treatment plant.

| Type | Instance | Attributes |
|---|---|---|
| Pump | RawWater_01, RawWater_02 | Flow (L/min), Pressure (bar), Power (kW), Running |
| Pump | HighService_01, HighService_02 | Flow (L/min), Pressure (bar), Power (kW), Running |
| Clarifier | Clarifier_01 | Level (%), Turbidity (NTU) |
| StorageTank | FinishedWater_01 | Level (%), Turbidity (NTU), pH |
| Dosing | Chlorine_01, Fluoride_01 | FlowRate (L/h), Running, TankLevel (%) |
| UV | UV_01, UV_02 | Intensity (%), Running, LampHours |

MQTT topic pattern: `Plant/WTP/<Type>/<Instance>/<Attribute>`  
OPC-UA path pattern: `Objects/Plant/WTP/<Type>/<Instance>/<Attribute>`

---

## Fault injection

Faults are applied per-instance at runtime without restarting the simulator. The chat UI has an injection panel in the input area. You can also use the HTTP control plane directly:

```bash
# Inject a fault
curl -X POST "http://localhost:8090/fault?target=RawWater_01&mode=suction_starvation"

# Clear it
curl -X POST "http://localhost:8090/fault?target=RawWater_01&mode=normal"

# Check all instances
curl http://localhost:8090/status
```

Fault modes are equipment-specific. The injection panel only shows modes valid for the selected instance.

**Pump** (RawWater_01, RawWater_02, HighService_01, HighService_02)

| Mode | What it simulates |
|---|---|
| `suction_starvation` | Supply cut to a running pump. Flow ramps toward zero over ~50 s; pressure becomes erratic. Running stays True. |
| `run_status_fault` | Feedback bit stuck True while pump is actually off. Flow and Power read near zero. |
| `pressure_drift` | Transmitter calibration drift. Reported pressure diverges progressively from true value. |
| `cavitation` | Intermittent vapor formation. Flow collapses unpredictably; pressure spikes and dips rapidly. |

**Clarifier** (Clarifier_01)

| Mode | What it simulates |
|---|---|
| `level_sensor_fault` | Level transmitter noise. Reported level oscillates ±20% around true value. |
| `turbidity_spike` | Sedimentation failure or upstream contamination. Turbidity climbs above 4 NTU. |

**StorageTank** (FinishedWater_01)

| Mode | What it simulates |
|---|---|
| `level_sensor_fault` | Level transmitter noise. Reported level oscillates ±20% around true value. |
| `turbidity_spike` | Treatment failure or contamination. Finished water turbidity above 1 NTU. |

**Dosing** (Chlorine_01, Fluoride_01)

| Mode | What it simulates |
|---|---|
| `dosing_blockage` | Discharge line obstruction. FlowRate ramps to zero over ~50 s. Running stays True. |
| `tank_empty` | Chemical supply exhausted. TankLevel depletes to zero over ~130 s. |
| `run_status_fault` | Feedback bit stuck True while pump is actually off. FlowRate reads near zero. |

**UV** (UV_01, UV_02)

| Mode | What it simulates |
|---|---|
| `lamp_degradation` | Progressive UV lamp aging. Intensity ramps down to ~20% over ~120 s. |
| `lamp_failure` | Sudden lamp failure. Intensity drops to near zero immediately. |

---

## Audit and control

Beyond read-only diagnostics, the stack includes a compliance-grade audit trail and an operator-gated control layer.

### Session summaries

Every completed session — single-agent and multi-agent — writes a `session_summary` record containing the user question, equipment touched, the AI's diagnosis, overall status (Normal / Anomaly Detected / Fault Detected), and a confidence score. Action events (proposals and operator decisions) are linked to the session by ID.

These records are queryable by the AI itself in subsequent sessions. Ask *"what happened yesterday at 2am?"* and it reads the audit trail to narrate the incident rather than re-reading raw sensor data.

### Audit MCP tools

`audit-mcp` exposes four tools through the aggregator:

| Tool | Purpose |
|---|---|
| `list_incidents(date, hours_back)` | Fault and anomaly sessions in a date window |
| `get_session_summary(session_id)` | Full record: diagnosis, confidence, actions, decisions |
| `query_by_equipment(equipment_id, hours_back, affected_only)` | Sessions that examined a specific unit, or only those that found a problem on it |
| `query_history(start, end, equipment, affected_only)` | Narrative-ready correlated records for a time range |

A session records the units it examined (`equipment`) and the ones it found a problem on (`affected_units`). A search takes a unit's name or its `topology.yaml` ID. A session without `affected_units` didn't record them, which never means that the unit was healthy: `affected_only` counts such sessions apart.

`query_history` returns records pre-correlated in causal order: `fault detected → diagnosis → action proposed → operator decision → outcome`. The AI receives the structure and synthesizes the narrative — it does not need additional tool calls to tell the story.

### Encrypted audit log

`chat-ui/audit.jsonl` is encrypted at rest (AES-256-GCM, one random nonce per record) and tamper-evident (SHA-256 hash chain — each record commits to a hash of the previous encoded line). Any modification to a past record breaks the chain.

**Set up encryption:**

```bash
# Generate a key and add it to .env
python3 -c "import os, base64; print('AUDIT_KEY=' + base64.b64encode(os.urandom(32)).decode())" >> .env
```

Without `AUDIT_KEY` set the log falls back to unencrypted plaintext with a startup warning — suitable for local development, not production.

**Verify chain integrity:**

```bash
AUDIT_KEY=<your-key> python3 chat-ui/audit_verify.py chat-ui/audit.jsonl
# verbose: shows every record with ✓
AUDIT_KEY=<your-key> python3 chat-ui/audit_verify.py --verbose chat-ui/audit.jsonl
```

**Export / SIEM import:**

The `/api/audit/download` endpoint serves the raw encrypted file. Import it into your SIEM or compliance tool with the key; the encrypted blobs are what give the chain its integrity — do not decrypt before import. To decrypt locally for forensic review:

```bash
AUDIT_KEY=<your-key> python3 chat-ui/audit_verify.py --decrypt chat-ui/audit.jsonl > audit_plaintext.jsonl
```

**Log rotation:**

The "Clear Audit Log" button calls `/api/audit/clear`, which archives the current file to `audit.YYYYMMDDTHHMMSSZ.jsonl` and starts a fresh chain. Archives are retained alongside the live log. On Linux you can apply OS-level append protection after each rotation:

```bash
sudo chattr +a chat-ui/audit.jsonl
```

### Control actions and operator approval

`control-mcp` exposes three tools:

| Tool | Purpose |
|---|---|
| `propose_action(description, action_type, target, value)` | Request operator approval before any change |
| `set_setpoint(target, attribute, value)` | Write a new setpoint to the simulator |
| `clear_fault(target)` | Restore a unit to normal operation |

When the AI calls `propose_action`, the backend intercepts it before it reaches the MCP server. The SSE stream pauses, an approval dialog appears in the UI with the action details and rationale, and the stream blocks until the operator decides. Approval unblocks the stream and the AI proceeds with the execution tool. Denial returns a denial message to the AI, which acknowledges it and does not proceed.

Both outcomes are recorded in `action_events` with equal fidelity. *"AI proposed increasing chlorine setpoint, operator denied"* is compliance-relevant data. Denials are not second-class events.

Each decision also records who made it, in terms the deployment can stand behind. Nothing here signs in a person, so the record never names one. It says `shared-token` when chat-ui is exposed (the approval proves someone held `WATERWORKS_API_TOKEN`) and `local-console` on loopback (it proves someone could reach the host), both with `auth_method: shared_credential`. A timed-out proposal names no one. At startup chat-ui writes a `trust_mode_configured` record with the mode in force and the one `topology.yaml` asks for.

`facility.trust_mode` in `topology.yaml` decides what happens to a proposed action. The header shows the mode in force. Restart chat-ui after changing it.

| `trust_mode` | What happens |
|---|---|
| `supervised` (default) | The flow above: nothing is written until an operator approves |
| `advisory` | Agents only recommend. The proposal is recorded as `recommended` and shown without an approve button, and no agent can write to the plant. The operator makes the change in the plant's own controls, which still work |
| `collaborative`, `autonomous` | Not supported yet. They run as `supervised`, and the desktop and mobile pages say so |

### Setpoint ramping

Setpoint changes use a first-order lag rather than an instantaneous clamp. Each simulator tick moves the published value 10% of the remaining distance toward the target. The value approaches exponentially and snaps when within 0.01 units. This matches physical process behavior where actuators don't jump instantly to a new setpoint.

---

## Demo sequence

The UI is a plant topology graph — no chat input. Diagnosis is triggered by clicking on the graph: a **node** (individual equipment), an **area label** (process area), or the **plant name** in the status bar breadcrumb (whole plant). Each click opens a floating panel that fires the diagnostic query automatically. Follow-up questions go in the panel's footer input. Coming back to a node, area or breadcrumb level shows its earlier conversation until the page reloads; a new or more severe alarm there, or the panel's **Diagnose again** button, starts a fresh one.

### Basic diagnostic demo

1. Start all services (`./start.sh`) and open http://localhost:8080
2. Click the plant name in the status bar breadcrumb — a whole-plant summary opens and the AI queries all process areas automatically; this establishes a baseline
3. Inject a fault: click the ⚠ icon in the left sidebar → select `RawWater_01` → `suction_starvation`
4. Click the **RawWater_01** node on the graph — the diagnosis panel opens and the AI reads live sensor data to identify the condition without being told where the fault is
5. The verdict card shows **Fault Detected** with key observations and confidence. Click *Full analysis* to expand the full reasoning.
6. Open http://localhost:3000 — fault annotation visible on both dashboards at the same timestamp
7. Clear the fault: sidebar ⚠ icon → `RawWater_01` → `normal`. Click the node again to confirm recovery.

### Audit and control demo

1. Continue from the basic demo with a fault active on `RawWater_01`
2. In the node panel footer, ask: *"What corrective action would you recommend?"*
3. If the AI proposes an action, an approval panel slides up — review the rationale, then approve or deny
4. If approved: the AI calls `set_setpoint` or `clear_fault`; the value ramps toward the new target
5. In the panel footer, ask: *"Did the change take effect?"* — the AI reads live values to confirm
6. Click the document icon in the left sidebar to open the audit log in a new window — the proposal and operator decision are both recorded with equal fidelity
7. In the node panel footer, ask: *"What happened here in the last hour?"* — the AI uses audit tools to narrate the incident, diagnosis, and operator decision from the session record

### Agent memory demo

Requires a diagnostic session with a non-normal finding.

1. Complete the basic diagnostic demo — get a **Fault Detected** verdict
2. In the **RawWater_01** panel, save an **Operator note** insight, then inspect what was stored:
   - `data/specialist-memory/intake.md` — your note, with its time
   - The incident the diagnosis recorded. Query LadybugDB: `python -c "import ladybug as lb; db = lb.Database('data/ladybugdb/fieldworks.db', read_only=True); conn = lb.Connection(db); print(list(conn.execute('MATCH (i:Incident) RETURN i.session_id, i.status, i.confidence LIMIT 5').rows_as_dict()))"`
3. Click the **RawWater_01** node again — the Intake specialist now has your note in its prompt, without being told about it
4. In the panel footer, ask: *"Has RawWater_01 had this kind of problem before?"*
5. To inspect the full equipment history, ask: *"What is the incident history for the intake pumps?"* — the AI calls `get_equipment_history` which queries LadybugDB directly

### Knowledge / RAG demo

Uses the example docs shipped in `data/knowledge-docs/` — no setup required.

1. Click the **RawWater_01** node (or switch to **Multi** mode) and ask: *"What's the maximum sustained flow rate for the intake pumps, and what happens if we exceed it?"*
2. The specialist calls `memory__query_knowledge`, retrieves the relevant excerpt from `pump-operating-limits.md`, and answers with the actual documented limit (250 L/min) and cavitation risk — not an invented number
3. Ask a question that spans two docs, e.g. *"What should I check before restarting a UV reactor after maintenance?"* — the answer should draw on the lockout-tagout note in `clarifier-uv-manual-excerpt.md`
4. Drop your own `.md`/`.txt`/`.pdf` file into `data/knowledge-docs/` and call `ingest_knowledge_docs()` (or restart `memory-mcp`) to pick it up without re-ingesting the existing docs

### Historian long-horizon demo

Requires memory-mcp running and at least one DuckDB sync cycle completed (wait up to `DUCKDB_SYNC_INTERVAL`, default 1 hour after first start, or set `DUCKDB_SYNC_INTERVAL=60` for a faster first sync).

1. Click the **Multi** chip in the header to switch to multi-agent mode, then click the plant name in the status bar
2. In the plant panel footer, ask: *"Is there any correlation between pump pressure drops and turbidity spikes over the last 30 days?"*
3. The Historian specialist calls `memory__run_correlation` with a cross-equipment SQL query against DuckDB — watch the specialist badges update in real time
4. The response cites specific days and magnitudes rather than just recent readings
5. Ask: *"Which unit has had the most faults in the last month?"* — Historian queries `wtp_fault_events` in DuckDB
6. To confirm Historian is not using stale data for recent readings, ask: *"What is the current turbidity?"* — the Historian should use InfluxDB, not DuckDB, and note that live readings belong to the area specialists

---

## Dashboards

Grafana is available at **http://localhost:3000** (admin / waterworks by default. Change before any network-accessible deployment).

Two dashboards are pre-provisioned:

**WTP Process Data** — plant health KPIs, flow/pressure/quality trends, fault and AI query annotations.

**AI Metrics** — covers both single-agent and multi-agent sessions.

| Panel | What it shows |
|---|---|
| Questions Answered | One count per user question in both modes |
| Avg Response Latency | End-to-end latency from the user's perspective |
| Total Tool Calls | All tool calls across all agents |
| Errors | Error count across all agents |
| Est. Cost | Model-aware: Haiku $0.80/$4, Sonnet $3/$15, Opus $15/$75 per 1M in/out tokens |
| AI Activity During Faults | Tool calls and response latency over time, with fault annotations |
| Token Usage per Turn | Per-turn tokens, labeled by agent role |
| Tool Calls per Turn | Per-turn tool calls, same role grouping |
| Specialist Latency | Latency per specialist call — shows orchestrator vs. each specialist |
| Specialist Confidence | Diagnostic confidence (0–1) per specialist per session |
| Specialist Diagnostic Status | Color-coded Normal / Anomaly / Fault strip per specialist |

The bottom three panels are only populated in multi-agent mode. Fault annotations appear on both dashboards at the same timestamps.

InfluxDB UI is at **http://localhost:8086**.

---

## Context management

The chat backend actively manages the Claude API context window across a session.

**Prompt caching** — the system prompt and tool definitions are marked with `cache_control: ephemeral`. After the first API call in a session, both are served from Anthropic's prompt cache. On multi-turn sessions with many tool calls this reduces input token cost by 80–90% and cuts time-to-first-token noticeably.

**Token budget warnings** — when context usage crosses 70% of the context window, a `[System: ...]` instruction prepends the next tool result asking the model to be concise. At 85% it instructs the model to summarize and stop calling tools. Each threshold fires once per session.

**Dynamic system prompt** — on the first turn of a new session, the backend fetches two context blocks in parallel before the first API call. Process topology is loaded from MQTT (`get_full_topic_tree`) and injected as a compact grouped running-state summary (e.g. `Pumps: Running: RawWater_01, RawWater_02 | Stopped: HighService_01`). Fault history is loaded from InfluxDB (`wtp_fault_events`, last 10 events) and appended below. Both are cached — process state for 60 seconds, fault history per session. This eliminates the first-turn tool calls that would otherwise discover plant topology, reducing latency noticeably on the opening query.

**Context pressure metric** — `context_pressure` (a 0–1 ratio of `input_tokens / CONTEXT_WINDOW_TOKENS`) is written to InfluxDB and SQLite per turn. The sidebar shows a color-coded bar: green below 70%, amber at 70–85%, red above 85%.

**Tool selection guidance** — the system prompt instructs the model to use `get_full_topic_tree()` for broad queries and `read_topic_value()` only for targeted single-attribute reads. Without this, a full plant snapshot costs 34 sequential tool calls. With it, typically 1–3.

---

## Multi-agent diagnostic mode

The chat UI has a **Single Agent / Multi Agent** toggle. In multi-agent mode a query fans out to four specialist Haiku agents running in parallel, then a Sonnet orchestrator synthesizes their findings.

```
User query
    │
    ▼
Orchestrator (Sonnet — control tools)
    │
    ├── Intake specialist       (Haiku — mqtt + influxdb)
    │     RawWater_01, RawWater_02
    │
    ├── Treatment specialist    (Haiku — mqtt + influxdb)
    │     Clarifier_01, UV_01/02, Chlorine_01, Fluoride_01
    │
    ├── Distribution specialist (Haiku — mqtt + influxdb)
    │     HighService_01/02, FinishedWater_01
    │
    └── Historian specialist    (Haiku — influxdb + memory/DuckDB)
          All units, historical trends and long-horizon correlations
```

All four specialists run simultaneously via `asyncio.gather()`. Each is scoped to the tool subset relevant to its process area. The orchestrator synthesizes the four findings and, if a clear fault is detected, may propose a control action using the same operator approval flow as single-agent mode.

A follow-up question in the same conversation goes to the orchestrator alone, which reads the live values it needs instead of running all four specialists again.

The UI shows a chip for each specialist. Chips update in real time as events arrive and transition to a color-coded status (Normal / Anomaly Detected / Fault Detected) with a confidence score when each specialist completes.

Multi-agent mode requires a Claude API key. It is incompatible with the Deep Reasoning toggle.

---

## Reactive alarms

Phase 11 adds autonomous ISA-18.2 three-tier reactive monitoring. The system watches live MQTT sensor data and initiates diagnostic cycles without waiting for an operator query.

### How it works

```
MQTT broker
    │
    ▼
AnomalyMonitor          watches Plant/WTP/# against normal ranges in topology.yaml
    │                   fires after a sustained violation (default 30s, 2% dead zone)
    ▼
Deadband agent          Haiku — validates the anomaly is real and sustained
    │                   calls verify_sustained, get_trend_direction, check_confidence_threshold
    │                   returns ESCALATE or SUPPRESS
    ▼
ISA-18.2 severity router
    ├── advisory   ──►  surface alert in UI immediately, no model call
    ├── warning    ──►  one scoped specialist (Haiku) → diagnostic bubble in UI
    └── critical   ──►  one scoped specialist + orchestrator (Sonnet) → diagnostic bubble
                        orchestrator may call propose_action → operator approval pill
```

**Scoped routing:** each reactive cascade runs only the specialist that covers the faulting equipment rather than fanning out to all four agents. A `RawWater_01` fault routes to the Intake specialist only. This cuts reactive token spend by ~75% versus a full fan-out.

**Non-blocking approval:** when a reactive cascade proposes a control action, a pulsing orange pill appears in the header rather than interrupting the operator with an immediate modal. The operator clicks the pill when ready. Multiple pending proposals queue — the pill shows a count ("3 actions pending") and the dialog advances automatically after each approve or deny.

**Severity is defined in `topology.yaml`** per attribute and direction (`alarm_lo` / `alarm_hi`). Values are `advisory`, `warning`, or `critical`. The routing logic reads severity from the anomaly dict — no hardcoding.

chat-ui reads the severities from memory-mcp when it starts, and asks again every 10 seconds for any it couldn't get. Until they load, a critical alarm is handled as a warning, and **Service Health** says so.

### Enabling reactive mode

Reactive monitoring is opt-in and requires multi-agent mode to be active in the UI.

```bash
# .env — set to 1 to auto-start on backend launch
REACTIVE_ENABLED=1

# Or toggle from the UI: click the Multi chip in the header, then click the Reactive pill
```

The Reactive pill in the header starts and stops the monitor and Deadband loop at runtime without a restart.

### Reactive demo sequence

With no fault set, the simulated plant stays inside its normal ranges, so an alarm needs a fault (or a setpoint outside the range).

1. Start all services (`./start.sh`) and open http://localhost:8080
2. Click the **Multi** chip in the header to switch to multi-agent mode
3. Click the **Reactive** pill in the header to enable reactive monitoring
4. Wait for the pill to turn green — the anomaly monitor is now watching MQTT
5. Inject a fault: sidebar ⚠ icon → `RawWater_01` → `suction_starvation`
6. Within ~30–90 seconds a diagnosis panel opens autonomously for the affected node — no click needed
7. For critical events: a pulsing orange pill appears in the header. Keep working; click it when ready to review the proposed action
8. Inject a second fault on a different unit while the first pill is pending — the count increments. Approve or deny each; the panel auto-advances
9. Clear both faults via the sidebar ⚠ icon and watch the monitor stop firing

---

## Mobile page

A read-only page for a phone at `/mobile/`. It shows reactive alarms with their diagnoses, control actions awaiting approval on the desktop, and insight reviews waiting in the queue, all updated live. A phone that slept or reloaded catches up on the last 50 alarms and every pending approval. Approving and resolving stay on the desktop.

### Opening it

chat-ui binds to loopback by default, so a phone can't reach it until you choose how to expose it:

- **Same LAN:** set `BIND_HOST=0.0.0.0` and open `http://<computer-ip>:8080/mobile/?token=<WATERWORKS_API_TOKEN>` once. The page keeps the token and removes it from the address bar.
- **Tailscale (needed for notifications):** enable HTTPS certificates for your tailnet, run `tailscale serve --bg 8080`, set `WATERWORKS_REQUIRE_TOKEN=1`, and open `https://<computer>.<tailnet>.ts.net/mobile/?token=…` from a phone on the tailnet. Serve forwards to chat-ui on loopback, which would otherwise switch the token check off for the whole tailnet.

Once the token is set, every route that changes state or returns operator content requires it. The access log records it as `token=[redacted]`.

### Other plants

With the enterprise layer running, a row of plant chips under the header links to each plant's own mobile page. Each plant is its own origin with its own token, so a plant asks for its token the first time you open it.

### Notifications

The installed page can notify you of a critical alarm, a control action awaiting approval, and a newly queued review. Web Push needs HTTPS, so use the Tailscale setup above, then:

1. Set `VAPID_SUBJECT` in `.env` to a contact for this deployment: `mailto:you@example.com` or `https://your.host`.
2. On an iPhone (iOS 16.4 or later), open the page in Safari, choose **Add to Home Screen**, and open it from there.
3. Tap **Enable notifications**.

A notification for a waiting approval expires after 5 minutes, the same as the approval itself. The VAPID key pair is generated on first use at `chat-ui/vapid_private.pem`.

---

## Enterprise / multi-plant mode

M10 adds a layer above one or more plant checkouts for cross-plant questions.
Each plant is a full, independent copy of everything above (its own
simulator, aggregator, chat-ui, `.env`) — the enterprise layer coordinates
across them without ever holding a plant's own aggregator/MQTT/InfluxDB
credentials.

```
Operator question ("what's the status across the enterprise")
    │
    ▼
Enterprise orchestrator (:8020, Sonnet, Cascade-shaped)
    │  tools: get_plant_status(site_id), diagnose_plant(site_id, query) — nothing else
    ▼
diagnose_plant_mcp (:8200) — thin HTTP proxy, one call per relevant plant
    │
    ├── GET  <plant>/api/plant-status   fast path: cached rollup, near-instant,
    │                                    refreshed by that plant's own status_heartbeat
    └── POST <plant>/api/chat           slow path: live multi-agent diagnosis
```

The orchestrator defaults to `get_plant_status` for overview questions and
only falls back to a live `diagnose_plant` call for genuine drill-down or
when a plant has no cached status yet — a full cross-plant status check
this way completes in ~30s instead of minutes, since a live diagnosis is a
real multi-agent round-trip against that plant's sensors. When it uses the
fast path it says so, since a cached status can be up to ~1hr stale.

Cross-plant audit history works the same federated way, via a separate
`query_enterprise_history_mcp` (:8201) that fans a query out to each
plant's own `audit-mcp` and merges the results — nothing is replicated
into a central store; each plant's own `metrics.db` stays authoritative
for its own sessions.

In the chat-ui frontend, `SiteNav` lists every registered site and region.
Switching sites is a full browser navigation to that plant's own chat-ui
URL, not an in-app API repoint — deliberately, so no plant's origin ever
needs to accept cross-origin requests on a system with a live actuation
path (`control-mcp`'s `set_setpoint`).

### Enabling enterprise mode

Requires at least two plant checkouts running (each with its own `.env`,
ports offset per instance) and an `enterprise.yaml` listing them:

```yaml
regions:
  - name: East
    sites:
      - site_id: wtp1
        name: "Plant 1"
        chat_ui_url: http://localhost:8080
        aggregator_url: http://localhost:8100
      - site_id: wtp2
        name: "Plant 2"
        chat_ui_url: http://localhost:8081
        aggregator_url: http://localhost:8101
```

```bash
cd enterprise/diagnose_plant_mcp && uv run python server.py   # :8200
cd enterprise/query_history_mcp  && uv run python server.py   # :8201
cd enterprise/orchestrator       && uv run python backend.py  # :8020
```

### Demo sequence

1. Start two full plant checkouts (second one with an offset `.env`) plus
   the three enterprise-layer services above
2. Open the enterprise orchestrator's own UI and ask "what's the status
   across the enterprise" — expect a fast, per-plant answer citing each
   plant's last-checked time
3. Inject a fault on one plant's simulator, then ask again — the fast path
   won't reflect it until that plant's own heartbeat ticks; ask a
   drill-down question ("diagnose Plant 2 in detail") to force a live check
4. From a plant's own chat-ui, use `SiteNav` to jump to the other plant —
   note the full page navigation, not an in-app swap

---

## Agent memory

`memory-mcp` (:8006) gives specialists a four-store memory architecture so knowledge accumulates across sessions.

### Stores

| Store | What it holds | Where it lives |
|---|---|---|
| **LadybugDB** | Knowledge graph — topology, past incidents, observations, operator decision patterns | `data/ladybugdb/fieldworks.db` |
| **DuckDB (analytical)** | Analytical layer — 90-day rolling window synced from InfluxDB for long-horizon correlations | `data/duckdb/analytical.duckdb` |
| **DuckDB (knowledge)** | Chunked, embedded facility documentation for RAG — see [Knowledge documents](#knowledge-documents-rag) below | `data/duckdb/knowledge.duckdb` |
| **Specialist memory files** | Per-specialist markdown — the notes operators saved for that specialist | `data/specialist-memory/<name>.md` |
| **InfluxDB** | Raw sensor time series (already running) | InfluxDB :8086 |

`data/ladybugdb/`, `data/duckdb/`, and `data/specialist-memory/` are gitignored and created automatically on first start. `data/knowledge-docs/` is the exception — it's committed source content (the facility docs themselves), not generated state.

### What happens per session

**At session start** — each specialist's system prompt is prepended with the notes operators saved for it, if there are any: the newest ones, up to 12,000 characters. If older ones are left out, `chat-ui`'s log says how many.

**At session end** — for each non-normal finding:
- An `Incident` node is written to LadybugDB for each unit that the finding's `Affected units` line lists, linked to that unit and carrying the session ID. A finding without any records none; `chat-ui`'s log says so.
- Nothing is added to the specialist's memory file. Only an operator adds to it, by saving an **Operator note** insight.

**The Historian specialist** uses `run_correlation` against DuckDB for long-horizon analytical queries — "how often has RawWater_01 pressure dropped below 5 bar in the last 90 days?" — without re-reading raw time series through InfluxDB MCP. DuckDB is a materialized copy synced from InfluxDB on a schedule (`DUCKDB_SYNC_INTERVAL`, default 1 hour); Historian's system prompt directs it to use InfluxDB directly for anything from the last hour. It answers "has this happened before?" from `get_equipment_history`, the 10 newest incidents that name a unit. Historian has read-only access to memory tools — write tools are intentionally excluded and handled by the session coordinator.

### Graph schema

`fieldworks.memory`'s `schema.cypher` (ships as package data inside fieldworks-core) defines the full property graph: `Facility → ProcessArea → Equipment → EquipmentType → Attribute / FaultMode`, with dynamic layers for `Incident`, `Observation`, and `OperatorDecision`. `memory-mcp` seeds the static layer from `topology.yaml` on first boot (`fieldworks.topology.seed_topology`) — it checks for an empty graph, so it's a no-op on subsequent restarts.

### Knowledge documents (RAG)

Drop facility documentation — equipment manuals, maintenance procedures, operating limits, text-layer P&IDs — into `data/knowledge-docs/` as `.md`, `.txt`, or `.pdf` files. `memory-mcp` ingests the directory on every boot: each file is chunked, embedded locally (`fastembed`, no API key), and stored in `data/duckdb/knowledge.duckdb`. A content hash per file means unchanged docs are skipped on restart — only new or edited files get re-embedded.

Every specialist has the `memory__query_knowledge` tool available, so a mid-diagnosis question like *"what's the operating limit for this pump?"* is answered from the ingested docs rather than the specialist inventing an answer. Two example docs (`pump-operating-limits.md`, `clarifier-uv-manual-excerpt.md`) ship in the repo so this works out of the box.

v1 scope: text and text-layer PDFs only — scanned/image-only PDFs and CAD/image-format P&IDs aren't parsed (no OCR). An unsupported or unparseable file is skipped, not a hard failure for the rest of the directory.

### Graceful degradation

Both memory calls in `multi_agent_loop.py` are wrapped in `try/except`. If `memory-mcp` is unavailable, diagnostic sessions continue normally — specialists just don't receive prior-session context, and incidents are not recorded. `chat-ui`'s log names each session and unit it couldn't record.

### Linking incidents from before v3.10.0

Older versions saved incidents without linking them to a unit, so every history was empty. To link the ones that name a unit, stop the stack and run this in each plant's checkout:

```bash
cd memory-mcp
uv run python link_incidents.py           # shows what it would link
uv run python link_incidents.py --apply   # copies the database, then links
```

It never edits or deletes an incident, and a second run adds nothing.

### Archiving automatic memory entries from before v3.11.0

Older versions also added an entry to the specialist's memory file after every confident finding. Those entries fill the prompt and often blame a whole area. To move them out and keep what operators saved, stop the stack and run this in each plant's checkout:

```bash
cd memory-mcp
uv run python archive_memory.py           # shows what it would move
uv run python archive_memory.py --apply   # copies the files, then moves the entries
```

The entries go to `data/specialist-memory/archive/`. Nothing is deleted, and a second run moves nothing.

### Memory MCP tools

| Tool | Purpose |
|---|---|
| `get_topology()` | Full area → equipment → type tree |
| `get_specialist_context(area_id)` | Structured context for one process area: equipment, attributes, fault modes, tag bindings |
| `get_equipment_history(equipment_id)` | Past incidents, observations, and operator decision patterns for one unit |
| `get_writable_attributes()` | All writable attributes with tag IDs, confirmation requirements, write limits |
| `query_graph(cypher)` | Read-only Cypher escape hatch (write keywords rejected) |
| `record_incident(...)` | Write a diagnostic incident linked to equipment and session |
| `record_observation(...)` | Write a persistent specialist observation |
| `link_incident_precedes(...)` | Create a PRECEDES causality edge between two incidents |
| `run_correlation(sql)` | SELECT against DuckDB analytical layer |
| `get_specialist_memory(specialist)` | Read the whole memory file of a specialist |
| `append_specialist_memory(specialist, content)` | Append an operator's saved insight, with its time. Never offered to a model |
| `query_knowledge(query, equipment_id="", top_k=5)` | Semantic search over ingested facility documentation |
| `ingest_knowledge_docs()` | Manually trigger a re-scan of `data/knowledge-docs/` |

---

## Configuration

All configuration lives in `.env`. Copy `.env.example` to get started. The defaults work for a local run without changes except for `ANTHROPIC_API_KEY`.

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | _(empty)_ | Required for Claude models |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama base URL |
| `INFLUXDB_TOKEN` | `waterworks-dev-token` | Set once at first `docker compose up` |
| `INFLUXDB_ORG` | `waterworks` | InfluxDB organisation |
| `INFLUXDB_BUCKET` | `waterworks` | Default bucket for all data |
| `TOPOLOGY_FILE` | _(repo root)_ | Optional path override for `topology.yaml` |
| `PUBLISH_INTERVAL` | `2.0` | Simulator tick rate in seconds |
| `OPCUA_PORT` | `4840` | OPC-UA server port |
| `CONTROL_PORT` | `8090` | Simulator fault/setpoint control HTTP port |
| `CONTEXT_WINDOW_TOKENS` | `200000` | Context window size for budget warnings |
| `MEMORY_MCP_PORT` | `8006` | memory-mcp SSE port |
| `LADYBUG_DB_PATH` | `../data/ladybugdb/fieldworks.db` | LadybugDB database directory |
| `DUCKDB_PATH` | `../data/duckdb/analytical.duckdb` | DuckDB analytical file |
| `SPECIALIST_MEMORY_DIR` | `../data/specialist-memory` | Per-specialist markdown files |
| `DUCKDB_SYNC_INTERVAL` | `3600` | Seconds between InfluxDB → DuckDB syncs |
| `KNOWLEDGE_DUCKDB_PATH` | `../data/duckdb/knowledge.duckdb` | DuckDB knowledge/RAG file (separate from `DUCKDB_PATH`) |
| `KNOWLEDGE_DOCS_DIR` | `../data/knowledge-docs` | Directory of facility docs (`.md`/`.txt`/`.pdf`) ingested on every `memory-mcp` boot |
| `AUDIT_KEY` | _(empty)_ | Base64-encoded 32-byte AES key for audit log encryption. Unset = plaintext (dev only). |
| `AUDIT_LOG_PATH` | `chat-ui/audit.jsonl` | Override the audit log file path. |
| `REACTIVE_ENABLED` | `0` | Set to `1` to auto-start reactive monitoring on backend launch. Can also be toggled from the UI. |
| `REACTIVE_MODEL` | `claude-haiku-4-5` | Model for Deadband agent and reactive specialist calls. |
| `REACTIVE_MIN_DURATION` | `30` | Seconds a violation must persist before AnomalyMonitor fires. |
| `REACTIVE_COOLDOWN` | `60` | Seconds before the same instance can trigger again after a full cascade. |
| `SIGNAL_SILENT_AFTER` | `60` | Seconds without a live message before AnomalyMonitor treats a signal's last value as old. Must be longer than the slowest tag's publish interval, or that tag's faults are never reported. `0` turns the limit off, for devices that publish only on change. |
| `MQTT_BROKER_URL` | `localhost:1883` | MQTT broker address for AnomalyMonitor. |
| `BIND_HOST` | `127.0.0.1` | chat-ui listen address. Anything but loopback requires `WATERWORKS_API_TOKEN`. |
| `WATERWORKS_API_TOKEN` | _(generated at startup)_ | Shared token for gated routes when chat-ui is exposed. Pin it so a phone's saved token survives restarts. |
| `WATERWORKS_REQUIRE_TOKEN` | `0` | Set to `1` behind a reverse proxy on the same host (Tailscale Serve, Caddy) to keep the token check on. |
| `VAPID_SUBJECT` | _(empty)_ | Contact for Web Push services, `mailto:` or `https://host`. Notifications stay off until it is set. |
| `VAPID_KEY_PATH` | `chat-ui/vapid_private.pem` | Where the Web Push key pair is generated and kept. |

> **Note:** `INFLUXDB_TOKEN` and the other `DOCKER_INFLUXDB_INIT_*` values are only used on a fresh volume. After the first `docker compose up` they are baked in. Reset with `docker compose down -v`.

---

## Project layout

```
waterworks-ai/
├── topology.yaml           Plant topology — equipment types, instances, fault modes, process areas
│                             (LadybugDB's schema.cypher ships inside fieldworks-core as package data
│                             since the M8 port — no local ladybugdb/ directory in this repo anymore)
├── simulator/              Dual MQTT+OPC-UA WTP simulator with fault injection
│   ├── simulator.py        Entrypoint — asyncio loop, paho MQTT, asyncua, HTTP control plane
│   ├── topology.py         Loader/validator for topology.yaml
│   ├── instances.py        INSTANCES built from topology.yaml at startup
│   ├── generators.py       RandomWalk and OscillatingBool value generators
│   └── faults.py           FaultMode enum, TYPE_FAULT_MODES built from topology, FaultState machine
├── influxdb-mcp/           FastMCP server :8003 — write_point, query, list_measurements
├── audit-mcp/              FastMCP server :8004 — session/action history query tools
├── control-mcp/            FastMCP server :8005 — propose_action, set_setpoint, clear_fault
├── memory-mcp/             Thin MCPServer wrapper around fieldworks.memory (:8006)
│   ├── server.py           Instantiates GraphClient/AnalyticalClient/KnowledgeClient/SpecialistMemory
│   │                         from fieldworks-core; tool definitions; lifespan seed/ingest hooks
│   ├── topology.py         Loader for topology.yaml (memory-mcp layer)
│   ├── link_incidents.py   One-time repair: links old incidents to their units
│   ├── archive_memory.py   One-time cleanup: moves automatic entries out of the memory files
│   └── requirements.txt
├── chat-ui/                Starlette/SSE backend + Vue 3 frontend
│   ├── backend.py          Routes: /api/chat, /api/health, /api/fault, /api/action/respond, /api/push/*
│   ├── topology.py         Loader for topology.yaml (chat-ui layer)
│   ├── claude_loop.py      Claude API streaming loop — MCP tools, propose_action intercept
│   ├── multi_agent_loop.py Fan-out to specialist agents + orchestrator; memory injection + recording
│   ├── monitor.py          AnomalyMonitor — MQTT watcher, sustained-violation detection, ISA-18.2 severity
│   ├── deadband.py         Deadband agent — Haiku signal validator, ESCALATE/SUPPRESS decision
│   ├── reactive_loop.py    Reactive loop — anomaly queue, Deadband gate, tiered cascade routing
│   ├── status_heartbeat.py Periodic per-plant status rollup — cached fast path for enterprise mode
│   ├── openai_loop.py      OpenAI-compatible loop for Ollama
│   ├── mcp_client.py       MCP aggregator client (pooled session + per-url tool cache, cleared on tools/list_changed)
│   ├── session_store.py    session_summaries + action_events tables in metrics.db
│   ├── control.py          asyncio Future registry for the operator approval flow
│   ├── auth.py             Token gate, approver identity, access-log redaction
│   ├── recent_alerts.py    Last 50 alarms + pending approvals, for clients that reconnect
│   ├── push.py             Web Push: VAPID key, subscriptions, notifications
│   ├── mobile/             Read-only mobile PWA (plain JS, no build step)
│   ├── metrics.py          ai_metrics → InfluxDB + SQLite per turn
│   ├── audit.py            JSONL audit log — AES-256-GCM encrypted, hash-chained, append-only
│   ├── audit_verify.py     CLI: verify chain integrity or decrypt for forensic export
│   ├── providers.json      LLM provider and model configuration
│   ├── frontend/           Vue 3 + Vite + TypeScript source (edit here)
│   └── static/             Vite build output served by backend (do not edit directly)
├── tests/                  Import-level test suite (pytest, no infrastructure required)
├── mqtt-influx-bridge/     Subscribes Plant/WTP/# → writes wtp_process to InfluxDB
├── topology-builder/       FastMCP server :8007 — MQTT/OPC-UA discovery, confidence-scored
│                             inference, LadybugDB seeding for building a topology.yaml against
│                             a real (non-simulated) plant. discovery.py talks to MQTT/OPC-UA
│                             directly, not through the aggregator (discovery predates topology).
├── enterprise/             M10 multi-plant layer — shared across every plant, run once
│   ├── plant_registry.py       Loads enterprise.yaml → {site_id: chat_ui_url, ...}
│   ├── diagnose_plant_mcp/     FastMCP server :8200 — diagnose_plant + get_plant_status,
│   │                             thin HTTP proxy of each plant's own chat-ui, no direct
│   │                             aggregator/MQTT/InfluxDB access of its own
│   ├── query_history_mcp/      FastMCP server :8201 — federated cross-plant audit history
│   └── orchestrator/           Starlette app + Cascade-shaped loop (:8020); only tool is
│                                 diagnose_plant/get_plant_status — never a plant's own tools
├── docs/                   ARCHITECTURE.md (system overview) + demo screenshots
├── mcp-aggregator/
│   ├── server/             Git submodule — aggregator server code (:8100)
│   └── backends.json       Endpoint template; start.sh fills ports from .env into backends.rendered.json
│                             mqtt/opcua entries are stdio — the aggregator spawns the
│                             fieldworks-adapters mqtt-mcp/opcua-mcp binaries itself
│                             (installed via cargo, see Prerequisites; not vendored here)
├── data/
│   ├── ladybugdb/          Gitignored — LadybugDB database files (auto-created on first start)
│   ├── duckdb/             Gitignored — analytical.duckdb + knowledge.duckdb (auto-created on first start)
│   ├── specialist-memory/  Gitignored — per-specialist markdown memory files (auto-created on first start)
│   └── knowledge-docs/     Committed — facility docs (.md/.txt/.pdf) ingested by memory-mcp for RAG
├── docker/
│   ├── mosquitto/          mosquitto.conf (anonymous, persistence on)
│   └── grafana/            Provisioned InfluxDB datasource and dashboards
├── docker-compose.yml      Mosquitto + InfluxDB 2.7 + Grafana (named volumes)
└── .env.example            All environment variables with defaults
```

---

## Extending

**Add a new process unit:** add an entry under `instances` in `topology.yaml`. It appears in MQTT, OPC-UA, and the specialist system prompts on next restart — no Python changes required.

**Add a new process area:** add an entry under `process_areas` in `topology.yaml` with an `instances` list, `data_sources`, and `description`. A new specialist agent appears in multi-agent mode on next restart. Run `npm run build` in `chat-ui/frontend/` to reflect any topology-driven UI changes.

**Add a new fault mode:** add a member to `FaultMode` in `simulator/faults.py`, a corresponding `_method` in `FaultState`, and an entry under the relevant equipment type's `faults` in `topology.yaml`. The HTTP control plane and specialist heuristics pick it up automatically.

**Add an MCP server:** give every tool `annotations=` (read-only, non-destructive write, or destructive; see `control-mcp/server.py`). An unannotated or destructive tool is never offered to a model. Then add an entry to `mcp-aggregator/backends.json`. The aggregator discovers and prefixes its tools at startup and keeps retrying a backend that isn't up yet; chat-ui picks up late tools through `tools/list_changed`. Use the management API (`POST /backends`, SSE/HTTP backends only) to add backends at runtime without a restart.

**Add a Grafana dashboard:** drop a JSON dashboard file into `docker/grafana/provisioning/dashboards/` and add a dashboards provisioning YAML alongside it.

## Releasing

`VERSION` holds the number of the latest release. To make a new one, open a PR that changes it, merge it, then create the GitHub release with the tag `v<VERSION>` on `main`. The release workflow fails if the tag and the file differ.
