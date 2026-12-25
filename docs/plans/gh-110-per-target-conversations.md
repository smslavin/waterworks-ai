# Plan: Keep each target's panel conversation when switching away and back

Issue: #110 · Status: done · Accepted: 2026-12-25

## Intent
Switching from UV_01 to RawWater_01 and back re-runs UV_01's diagnosis. Within one page
load, returning to a node, area or plant level shows its earlier conversation.

## Decisions (the issue's open question)
- **Stale** means a new or more severe alarm on that target since its last turn started. A
  stale conversation is replaced by a fresh diagnosis on return. For an area, any of its
  nodes counts; for the plant level, any node. Region and enterprise levels never go stale
  by themselves: this page doesn't receive other plants' alarms.
- **Age alone never re-runs a diagnosis**, since each one costs tokens. The panel shows when
  the last answer arrived ("12 min ago").
- **"Diagnose again"**, a button in the panel header, starts fresh on purpose.
- **Switching to another node still stops a running diagnosis**, as today, so clicking through
  nodes doesn't pay for each. If it was the first turn, returning starts fresh. If it was a
  follow-up, the last finished turn comes back with the question in the input box.
- **Closing and reopening the same panel** resumes it too. Today that re-diagnoses.

## How it works
- Chat keys name the target: `node:UV_01`, `area:Intake`, `plant:region`.
- `conversationLog`, `history`, `currentQuestion` and the turn's start and finish times move
  from `usePanelStream` into `stores/chat.ts`, under that key.
- `usePanelStream(key)` takes a getter, so its computed values follow the active target. A new
  `open(prompt)` resumes the kept conversation, or calls `begin()` if there is none or it is stale.
- `stores/alarm.ts` records when each node last had an alarm added or raised in severity.
  Alarm ids are `<node>_<attribute>`, so an acknowledged alarm that fires again has the same
  id; a timestamp catches it.

## Files that change
In `chat-ui/frontend/src/`:
- `stores/chat.ts`, `stores/alarm.ts`, `composables/usePanelStream.ts`, `composables/useVerdict.ts`
- `components/panels/NodePanel.vue`, `AreaPanel.vue`, `PlantPanel.vue`: keys, `open()`, the
  button and the age.
- `components/panels/PanelHistory.vue`: collapsed turns reset when the target changes, not
  only when the list shrinks.
- `tests/components/PanelTranscript.test.ts`, `tests/composables/*`: new tests.

Also `scripts/ui-check.mjs` (a switch-away-and-back step) and `chat-ui/static/` (rebuilt).

## Order of work
1. Move the conversation state into the store, keys unchanged. Existing tests pass.
2. Keys per target and `open()`, NodePanel first, then Area and Plant.
3. Interrupted turns, then alarm staleness.
4. The button and the age.
5. `scripts/verify.sh --all`, build, browser check, review against `REVIEW.md`.

## Risks
- **An answer lands in the wrong conversation.** Each stream keeps the key it started with,
  so late text can't follow the panel to another target. Tested with overlapping streams.
- **An operator acts on an old answer.** The age is always visible, and a new alarm forces a
  fresh diagnosis.
- **PlantPanel changes behavior.** It watches only `activePanel`, so going from Plant to Region
  while it's open changes the title but keeps the old answer. Per-level keys fix that: each
  level gets its own conversation.

## Rejected alternatives
- **Re-diagnose after a fixed time**: spends tokens with no sign that anything changed.
- **Let streams finish in the background after a switch**: every node clicked in passing would
  cost a full diagnosis.
- **One component instance per target (`KeepAlive`)**: keeps DOM and streams alive for each
  target and ties the conversation to the component.

## Proof
- New tests: returning to a node shows its earlier turns and sends no request; a new alarm on
  that node sends one, and an alarm on another node doesn't; "Diagnose again" starts fresh;
  an interrupted first turn restarts; an interrupted follow-up restores its question; Plant
  and Region hold separate conversations.
- `PanelTranscript.test.ts` › "starts a fresh conversation when the panel switches node" and
  the other existing component tests pass unchanged. `usePanelStream` tests change only if
  its signature requires it.
- `scripts/verify.sh --all` ends with `VERIFY OK`.
- Browser: `ui-check.mjs` screenshots of UV_01 → RawWater_01 → UV_01, floating and pinned.

## Changes during build
- `useSSE.ts` also changed. A stopped stream now writes nothing more and can't remove a newer stream's controller, and failures are flagged so a first diagnosis that failed is retried on return instead of showing its error again.
- A warning that turns critical now updates the alarm already in the strip. It used to stay "warning" there while its node turned red; telling "more severe" from "repeated" needed the current severity.
- Collapsed turns and scroll position reset by keying the panel's scroll area on the target, not by a prop on `PanelHistory`.
- The button is its own component, `DiagnoseAgainButton.vue`, and the age label its own function, `utils/agoLabel.ts`. New panel tests are in `PanelReturn.test.ts`; every existing test passes unchanged.
- `README.md` gained a sentence on returning to a target.
- Browser check ran against `vite preview` with recorded streams, floating and pinned. Not run against the live stack.
