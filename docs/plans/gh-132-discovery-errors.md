# Plan: Say why a discovery failed, and when a crawl is partial

Issue: #132 · Status: done · Accepted: 2026-12-26

## Intent
When the topology builder can't reach a broker or an OPC-UA server, show the adapter's own message
instead of "unhandled errors in a TaskGroup". When an OPC-UA crawl misses folders, say so before
the operator relies on the result.

## What reading the code found
- **Any error raised inside the adapter session is wrapped**, in `discover_mqtt_topics()` and
  `discover_opcua_nodes()` alike. Reproduced for a refused connection, a crawl that fails partway
  and an adapter that exits at startup. An adapter that isn't installed is the exception: its
  "No such file or directory: 'opcua-mcp'" already gets through.
- **Only OPC-UA crawls have `problems`.** `crawl_mqtt()` returns a plain list or raises.
- **There is no review panel to show them in.** The Vue rewrite (f1cb6db) dropped the UI that
  called `POST /api/topology/commit`. On today's configuration page, "Discover" waits 2.2 seconds
  and always shows "3 nodes found", and "Commit Topology" only resets that label. The assistant
  still tells the operator to click a 'Commit to DB' button, which doesn't exist.
- **topology-builder is locked to core 1.3.0**, so this also brings in the rewritten OPC-UA crawl
  (1.11.0): one browse per folder instead of one depth-limited tree.

## Decisions (the issue's open questions)
- **The assistant reports `problems`.** There is no working panel to add them to. Building one is
  a separate issue.
- **`preview_discovered_topology` lists them too, in full.** It is the document an operator
  reviews, so it must not look complete when it isn't.
- **`get_discovery_progress` returns at most 20**, then one line saying how many more there are
  and that the preview lists them all. A server that denies access to most folders could
  otherwise fill the assistant's context.
- **A partial crawl keeps `status: complete`.** Discovery finished, and a new status would break
  whoever polls for `complete`.

## Files that change
- `topology-builder/discovery.py`: one helper, `_run_adapter(command, connect_args, target,
  crawl)`, owns the session for both functions. It catches an `Exception` inside the session,
  leaves the session, then raises it. Cancellation is not caught. `discover_opcua_nodes()`
  returns core's `CrawlPaths`.
- `topology-builder/server.py`
  - Sessions gain `problems: []`, filled from the OPC-UA crawl.
  - `get_discovery_progress` returns `problems`, capped as above. Its description tells the
    assistant to report `problems` and `stats.opcua_error` with the results, because tags are
    missing in both cases.
  - `_preview_yaml()` adds `problems` and `opcua_error`, each only when there is something to say.
- `chat-ui/claude_loop.py`: step 3 of the topology workflow says the same.
- `topology-builder/requirements.txt`, `pyproject.toml`, `uv.lock`: `fieldworks-core[adapters]>=1.11.0`.
- `README.md`: opcua-mcp 1.2.0, and what an older one does (folders over 1000 tags are cut, and
  `problems` names them). mqtt-mcp stays at 1.1.0.
- `tests/fake_opcua_adapter.py` (new): a small MCP server with modes for refused, failing partway,
  partial and complete.
- `tests/test_topology_builder_discovery.py`, `tests/test_topology_sessions.py`: tests below.

## Other repos
None. core 1.11.0 and opcua-mcp 1.2.0 are released.

## Order of work
1. Move to core 1.11.0 and rebuild the root `.venv` (`scripts/verify.sh --setup`).
   `scripts/verify.sh` after each step.
2. Failing tests, committed and locked.
3. The session helper, then `problems` in the server and the prompt.
4. README. Then a live run against real adapters.

## Risks
- **The new crawl can change what OPC-UA discovery finds.** Deeper tags now appear, and paths may
  differ. The live run compares the instances found with core 1.3.0 and 1.11.0 on the simulator.
- **An error while the session closes could hide the first one.** The helper has the first error
  in hand by then, so it raises that one.
- **The assistant might not pass `problems` on.** It is an instruction, not a guarantee. The
  preview shows them regardless.

## Rejected alternatives
- Unwrap the `ExceptionGroup` in `server.py`: shorter, but every future caller of `discovery.py`
  would need to do it too, and it has to guess which of several inner errors matters.
- Put `problems` in `stats`, beside `opcua_error`: `stats` holds counts, and a list there is easy
  for the assistant to miss.
- Fail the session on a partial crawl: the MQTT results and the folders that were read are useful.

## Proof
- Through a real MCP session with the fake adapter: refused connection, `CrawlError` partway and
  an adapter that exits all give their own message, with no "TaskGroup" in it.
- Both `error` (MQTT) and `stats.opcua_error` carry that message. With `opcua_error` set, the
  session is still `complete` and has the MQTT instances.
- `problems` reaches `get_discovery_progress` and the preview. It is empty for a complete crawl.
  With 25, progress gives 20 plus the "5 more" line, and the preview gives 25.
- Live: a refused port for each protocol with mqtt-mcp 1.1.0 and opcua-mcp 1.2.0, and a full
  discovery of the simulator.
- `scripts/verify.sh` ends with `VERIFY OK`.

## Changes during build
- The live run used a scratch Python MQTT broker, because Docker wasn't running. The simulator and
  both adapters were the real ones.
- **OPC-UA discovery found nothing on core 1.3.0**, and nobody was told. The simulator's 10 units
  came from MQTT alone (`inferred`, 0.75). On 1.11.0 the same 10 are confirmed by both protocols
  (`verified`, 0.95).
- The fake adapter also stands in for mqtt-mcp, so both protocols go through the same tests.
