# Plan: Pin the diagnostic panel into a right-side drawer

Issue: #101 · Status: accepted · Accepted: 2026-12-20

## Intent
Floating node/area/plant panels suit a quick glance but not a multi-turn conversation.
Add a pin that moves the open panel into a ~380px drawer on the right, with the
topology canvas shrinking to make room. The issue says the work is deferred post-MVP
and unscheduled; this plan gets it ready to pick up.

## Decisions (recorded in the issue)
- All three panels (Node, Area, Plant) can be pinned. Pinning is a display mode, not a
  per-panel feature.
- While pinned, clicking another node switches the drawer to that node and starts its
  conversation, as a click does today. Only one panel is open at a time.
- The pin setting survives a reload (localStorage). Which panel was open does not.

## How it works
Today the three panels render inside `#topo-canvas`, positioned absolutely next to
their node (`useNodePanel.positionPanel`), and only one is open at a time
(`ui.activePanel`). Pinning changes where the panel renders, not which panel is open:

- `App.vue` gets a sibling of `#topo-canvas` inside `.app-canvas-wrapper`:
  `<aside id="panel-drawer">`, 380px wide, shown when `ui.panelPinned && ui.activePanel`.
  The wrapper is already a flex row, so the canvas shrinks. `TopoEdges`' existing
  `ResizeObserver` on `#topo-canvas` redraws the edges.
- Each panel wraps its root in `<Teleport defer to="#panel-drawer" :disabled="!ui.panelPinned">`
  (Vue 3.5). Teleport moves the DOM but keeps the component instance, so pinning or
  unpinning mid-conversation keeps the stream and the follow-ups.
- A `docked` class (applied when pinned) switches the panel to static layout: full
  drawer width and height, no arrow, internal scroll. `positionPanel()` is skipped
  while pinned.
- A shared `PinButton.vue` sits in each panel's header and calls `ui.togglePanelPin()`.

## Files that change
- `chat-ui/frontend/src/stores/ui.ts`: `panelPinned` (read from and written to
  localStorage key `waterworks.panelPinned`), `togglePanelPin()`.
- `chat-ui/frontend/src/App.vue`: the drawer `<aside>`. The canvas click handler calls
  `dismissPanels()` only when not pinned.
- `chat-ui/frontend/src/components/panels/PinButton.vue` (new).
- `chat-ui/frontend/src/components/panels/NodePanel.vue`, `AreaPanel.vue`,
  `PlantPanel.vue`: Teleport wrapper, the `docked` class and styles, PinButton in the
  header, and no repositioning while pinned.
- `chat-ui/frontend/src/tests/composables/useUIStore.test.ts` (extended):
  pin toggle and persistence.
- `chat-ui/frontend/src/tests/components/PanelDrawer.test.ts` (new): mounts App-level
  layout; see Proof.

## Order of work
1. ui store: `panelPinned` + `togglePanelPin()` + localStorage, with tests.
2. Drawer `<aside>` in App.vue, and the pinned-aware canvas click.
3. NodePanel: Teleport, the `docked` styles, PinButton, the reposition guard. Test.
4. AreaPanel and PlantPanel: the same treatment.
5. `scripts/verify.sh --all`, then `npm run build` and a manual pass in the browser
   (see Proof).

## Risks
- **Canvas click now behaves differently when pinned.** A pinned drawer that closed on
  every click on empty canvas would defeat the pin, so the click doesn't dismiss it.
  Escape still closes the panel, and unpinning returns it to floating. I made this call
  myself; it isn't one of the decisions recorded in the issue.
- **Narrow windows.** 380px taken from a small laptop screen crowds the topology
  columns. The plan gives the canvas a `min-width` and lets the columns scroll rather
  than overlap. It adds no breakpoint logic; the phone has its own `/mobile/` page.
- **Edge geometry during the transition.** Edges use `getBoundingClientRect`. The
  existing `ResizeObserver` covers the resize, but a CSS width transition would redraw
  them on every frame, so the drawer appears without one.
- **Teleport target timing.** The `<aside>` must exist before a panel teleports into
  it. `defer` waits for the app to mount, and the `<aside>` stays in the DOM (hidden
  when empty, not `v-if`), so the target never disappears under a mounted panel.
- **Breaking positioned-panel tests.** Panel behavior when unpinned is unchanged and
  existing tests must pass untouched.

## Rejected alternatives
- **Separate drawer components** (a DrawerNodePanel next to NodePanel): duplicates
  panel layout that gh-29 consolidated into `usePanelStream`, and pinning
  mid-conversation would lose the stream.
- **Drawer overlays the canvas instead of compressing it**: the issue asks for
  compression, and an overlay would hide the right-hand column of nodes.
- **Keeping the pinned conversation while a click opens a second floating panel**:
  declined in the issue. Chat state is keyed by panel type (`'node'`), so it would mean
  re-keying by target.

## Proof
- ui store test: `togglePanelPin()` flips `panelPinned` and writes localStorage; a fresh
  store reads it back.
- Drawer test: with `panelPinned`, opening a node renders NodePanel inside
  `#panel-drawer`, not `#topo-canvas`; clicking another node switches the drawer's
  node; a canvas click leaves it open; Escape closes it.
- Drawer test: toggling the pin mid-stream keeps `conversationLog` (the instance
  survives the teleport).
- Existing panel tests pass unchanged.
- `scripts/verify.sh --all` ends with `VERIFY OK`.
- Manual, after `npm run build`: pin a node panel and the canvas narrows with edges
  redrawn; hold a three-turn conversation; reload and pinning is still on; unpin and
  the panel floats beside its node again.

## Changes during build
- The pinned-aware canvas click lives in the ui store (`canvasClicked()`), not inline in App.vue, so it's unit-tested. While pinned it still closes flyouts and the site nav.
- Narrow windows: rather than a canvas `min-width` with scrolling columns, the drawer shrinks (`flex: 0 1 380px`, `min-width: 300px`) and the canvas keeps `min-width: 0`. Scrolling the canvas would offset the edge geometry, which TopoEdges computes from `getBoundingClientRect`.
- Drawer test lives in `src/tests/components/PanelDrawer.test.ts`, with a small harness that mirrors App.vue's canvas/drawer layout instead of mounting App.vue (which fetches on mount). Mutation-checked: with the Teleport disabled, 4 of its 6 tests fail.
- Tests stub `localStorage` with an in-memory one: Node's experimental global shadows jsdom's in this environment. The store already falls back to "unpinned" when storage throws.
- `chat-ui/static/` rebuilt and committed with the source.
- Manual browser pass not done in this session (no browser available to the build). Still to do before merge: pin a panel, three-turn conversation, reload, unpin.
