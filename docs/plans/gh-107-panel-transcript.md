# Plan: Diagnostic panels show the whole conversation

Issue: #107 · Status: accepted · Accepted: 2026-12-20

## Intent
In the node, area and plant panels, a follow-up replaces the previous answer, so an
operator can't scroll back. After this change, earlier questions and answers stay
visible above the current turn. Older turns are collapsed to their verdict card, with
an expand control for the full analysis.

## Root cause
The model has the whole conversation: `usePanelStream.sendFollowUp()` sends
`conversationLog` (every earlier turn) to `/api/chat`. The display has only the
latest turn. `stores/chat.ts` holds one `content` string and one `verdict` per panel
key, and `startStream()` clears both, so each follow-up wipes the previous answer
and its card.

## Decisions (recorded in the issue)
- Follow-up turns keep their verdict blocks. Each turn shows its own card. Whether
  follow-ups should answer without a block is fieldworks-build/fieldworks-core#51.
- History lasts for the life of the panel: it resets when the panel switches to
  another node or area, or closes. Keeping it per node is #110.

## How it works
`usePanelStream` gets a `history` of finished turns, local to the panel instance.
`sendFollowUp()` can only run when no stream is in flight, so at that point the
current turn is complete. It snapshots the turn as
`{ question, content, verdict }` (verdict from `chat.verdict[key]`, the event the
backend already parsed) and pushes it onto `history` before starting the next stream.
`begin()` and `reset()` clear it, which gives the panel-lifetime rule for free:
switching node or area already calls them.

A new `PanelHistory.vue` renders `history` at the top of each panel's scroll area.
For each turn it shows:
- the operator's question (the first turn's automatic diagnosis prompt shows as
  "Initial diagnosis");
- a compact verdict card (status, confidence, overview, points), or a short text
  preview when the turn had no block;
- a per-turn "Full analysis" toggle, collapsed by default.

It then shows the current question, and the panel's existing markup renders the
current answer below it, unchanged. When a follow-up is sent, the panel scrolls to
the current question.

A past turn's analysis text is computed the way `useVerdict.analysisText` does it
today: content minus the exact `verdict.block`. That logic moves into a pure exported
function, `analysisOf(content, verdict)`, which both use. Nothing here parses text.

## Files that change
- `chat-ui/frontend/src/composables/usePanelStream.ts`: `history`, `currentQuestion`,
  snapshot in `sendFollowUp()`, cleared in `begin()`/`reset()`. `conversationLog`
  and what's sent to `/api/chat` are unchanged.
- `chat-ui/frontend/src/composables/useVerdict.ts`: extract `analysisOf()`; the
  `analysisText` computed calls it.
- `chat-ui/frontend/src/components/panels/PanelHistory.vue` (new).
- `NodePanel.vue`, `AreaPanel.vue`, `PlantPanel.vue`: render `<PanelHistory>` at the
  top of the scroll area; scroll to the current question on follow-up.
- `chat-ui/frontend/src/tests/components/PanelTranscript.test.ts` (written, see Proof).
- `chat-ui/static/` rebuilt.

## Order of work
1. Commit the failing tests alone (`Add failing test for #107`), then lock tests.
2. `analysisOf()` extraction. The existing `useVerdict` tests must pass unchanged.
3. `history`/`currentQuestion` in `usePanelStream`.
4. `PanelHistory.vue` and NodePanel. The transcript tests pass.
5. AreaPanel and PlantPanel.
6. Unlock, `scripts/verify.sh --all`, `npm run build`, review against REVIEW.md.

## Risks
- **The wrong verdict on a past turn.** The snapshot reads `chat.verdict[key]` before
  the next `startStream()` clears it. `sendFollowUp()` already refuses while
  streaming, so the snapshot always belongs to the finished turn.
- **Topology recoloring and status follow the wrong turn.** They come from the live
  stream's `specialist_done` and `verdict` events and still fire for the latest turn
  only. `PanelHistory` renders snapshots and dispatches nothing.
- **Long transcripts.** Each panel's scroll area already scrolls; history only adds
  to its height. Turns are small (a card plus collapsed text).
- **The three panels drift.** The past-turn markup lives once in `PanelHistory`; the
  panels only place it.

## Rejected alternatives
- **Render history from `conversationLog`**: it holds plain text, so earlier verdict
  cards would mean re-parsing FINDINGS/SUMMARY in the frontend, which gh-25 removed
  and CLAUDE.md forbids.
- **Keep history in `stores/chat.ts`**: a store is where #110's per-node history
  belongs. Putting it there now means deciding #110's keying early. Panel-local state
  is enough for the panel-lifetime rule and easy to move later.
- **Show all turns fully expanded**: the issue asks for older turns collapsed to
  their card, and a long conversation would bury the current answer.

## Proof
- `PanelTranscript.test.ts`: "keeps the earlier answer visible after a follow-up",
  "shows the operator's follow-up question", "keeps every earlier turn across several
  follow-ups" pass. All three fail today, showing only the newest answer.
- `PanelTranscript.test.ts` › "starts a fresh conversation when the panel switches
  node" still passes (it passes today; it guards the decided lifetime).
- Existing `useVerdict`, `usePanelStream` and panel tests pass unchanged.
- `scripts/verify.sh --all` ends with `VERIFY OK`.
- Manual, in a browser: diagnose a node, ask two follow-ups, scroll back to the first
  card and expand its analysis; pinned (#101) and floating.

## Changes during build
- `useVerdict` also exports `statusKeyOf()`, so a past turn's card gets the same status color as the live one.
- Scrolling to the current question lives in `PanelHistory`, not in each panel: one place for all three.
- Found in review, fixed after unlocking: `PanelHistory` keyed expanded turns by position, so a new conversation inherited the old one's expanded turns. It now clears them when the history shrinks; a fifth test ("starts the next conversation with its earlier turns collapsed") covers it, mutation-checked.
- AreaPanel and PlantPanel have no transcript test of their own: they share `PanelHistory` and `usePanelStream`, and the type check covers their wiring. The browser check covers them.
- Manual browser check not done in this session.
