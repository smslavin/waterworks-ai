# Plan: Remove the configuration page that only pretends to work

Issue: #134 · Status: done · Accepted: 2026-12-26

## Intent
The configuration page reports a discovery and a commit that never happened. Remove it, and stop
the assistant from pointing at a button that doesn't exist. A working page follows once a commit
is safe.

## What reading the code found
- **A real commit would damage the graph today.** memory-mcp fills an empty graph from
  topology.yaml at first start. I ran a real discovery of the simulator, then committed it to a
  scratch copy of such a graph:
  - Every unit appeared twice: 10 became 20, and 33 tag bindings became 66. The graph calls a unit
    `raw_water_pump_1`; discovery calls it `RawWater_01`.
  - A second facility, `WTP_001`, appeared beside `wtp`. The route uses that ID when the caller
    sends none.
  - The new units had no type. Discovery says `centrifugal_pump`; topology.yaml says `pump`.
  - A corrected tag on a second commit was ignored.
  - Every commit reported 10 saved and 0 errors, including one that changed nothing.
- **An empty graph is no better.** The units are saved without an area or a type, so
  `get_topology()` returns none of them.
- **This logic is in fieldworks-core** (`GraphClient.seed_discovered_topology`), and is the same on
  its main branch.
- **No harm so far.** Nothing in the UI calls the route, the commit tool is hidden from models, and
  neither graph on this machine has a discovered unit in it.
- **The rest of the page is no more real.** Its nodes are the main graph's, and every one shows
  "verified" because the store sets that for all of them.

## Decisions (the issue's open questions)
- **Remove first, build later.** This plan removes the page. The working page gets its own issue,
  blocked by a core issue on what a commit does to an existing graph.
- **Remove the whole page, not just its buttons.** Without them it repeats the main graph and adds
  a made-up confidence.
- **Correcting a type, showing the assistant's discoveries, and merge or replace** move to those
  two issues.
- **`POST /api/topology/commit` stays.** It is gated and tested, and the working page needs it.

## Files that change
- `chat-ui/frontend/src/components/config/` (five files) and `components/header/ConfigButton.vue`:
  deleted. `App.vue` and `AppHeader.vue` stop using them.
- `chat-ui/frontend/src/stores/ui.ts`: `configMode` and its two functions go.
  `assets/base.css`: `--color-config` goes.
- `chat-ui/frontend/src/tests/`: `components/ConfigShell.test.ts` goes, and the `configMode` cases
  in `composables/useUIStore.test.ts`.
- `chat-ui/claude_loop.py` and `topology-builder/server.py` (`get_discovery_progress`): the
  'Commit to DB' wording goes. The assistant presents the results, says they are for review only
  and that nothing has been saved, and offers no way to save them.
- `tests/test_claude_loop_prompt.py`: a test that neither text names a commit button.
- `chat-ui/static/`: rebuilt with `npm run build`.

## Other repos
fieldworks-core, a new issue: committing a discovered topology duplicates the plant.

## Order of work
1. The failing prompt test, then the new wording. `scripts/verify.sh` after each step.
2. Remove the page and its tests. Rebuild. `scripts/verify.sh --all`.
3. Look at the header and main graph in a real browser.

## Risks
- **The assistant might still offer to save.** The test covers the instructions, not what a model
  says. The commit tool stays hidden from models either way.
- **Something else might use the page's store or color.** I found no other use. Type-check, lint
  and the browser tests would catch one.

## Rejected alternatives
- Connect the two buttons to the existing routes, as the issue first describes: it is the obvious
  fix, and the first click on Commit would duplicate the plant.
- Connect Discover and leave Commit out: honest, but it needs new routes and a review screen whose
  main purpose, saving, isn't possible yet.
- Disable the buttons with a note: leaves a page with nothing to do on it.

## Proof
- `tests/test_claude_loop_prompt.py`: neither text says 'Commit to DB', and both say nothing has
  been saved.
- Searching `chat-ui/frontend/src` for `configMode`, `ConfigShell` and `color-config` finds nothing.
- In a browser: the header has no gear button, and the main graph and panels still work.
- `scripts/verify.sh --all` ends with `VERIFY OK`.

## Changes during build
- The preview's header also advised committing through `POST /api/topology/commit`. That line is
  gone, with an assertion in `tests/test_topology_sessions.py`.
- The prompt test is in `tests/test_topology_builder_discovery.py`, beside #132's test of the same
  two texts.
- The README's screenshots still show the old gear button.
