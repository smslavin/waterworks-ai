# Plan: Panel transcript shows complete cards and earlier analysis

Issue: #112 · Status: accepted · Accepted: 2026-12-20

## Intent
After #107, a panel conversation still doesn't read as one. Verdict cards can show a
bare status with no observations, earlier turns hide their analysis, and a follow-up
scrolls every earlier turn out of view. After this change, cards carry the complete
block, earlier turns stay fully shown, and the previous turn stays in view.

## Root causes
1. **Empty card.** `annotate()` (`chat-ui/verdict.py`) sends the verdict once, as soon
   as `parse(final=False)` returns one. fieldworks-core's parser returns one when the
   streamed text ends right after `Confidence:`'s newline, before `Key observations:`
   arrives (fieldworks-build/fieldworks-core#52). The early verdict is never corrected.
   Verified with the installed core: `parse("FINDINGS:\nStatus: …\nConfidence: 0.7\n",
   final=False)` gives `points: []`. Predates #107.
2. **Hidden analysis.** #107 specified collapsed earlier turns. Decided 2026-12-20:
   fully shown instead.
3. **Scroll jump.** `PanelHistory` calls `scrollIntoView({ block: 'start' })` on the new
   question. That puts it at the top, so every earlier turn is above the fold, and it
   can also scroll ancestors: the topology canvas and the page.

## Files that change
- `chat-ui/verdict.py`: `annotate()` remembers the verdict it sent. At "done" it
  parses with `final=True` and sends a second verdict event when the final block
  extends the sent one (same block, more of it: `final.block.startswith(sent.block)`
  and the two differ). A different, later block doesn't replace the first, as today.
  The frontend already replaces the card on each verdict event (`setVerdict`).
- `chat-ui/frontend/src/components/panels/PanelHistory.vue`: turns start expanded; the
  per-turn toggle reads "Collapse ↑" / "Show analysis ↓" and tracks *collapsed* turns
  (still cleared when a new conversation starts). Replace `scrollIntoView` with a
  scroll of the nearest `.panel-scroll` ancestor only. It sets that container's
  `scrollTop` so the previous turn's card sits at the top and the new question
  shows beneath it.
- Tests (written, failing; see Proof): `tests/test_verdict.py`,
  `chat-ui/frontend/src/tests/components/PanelTranscript.test.ts`.
- `chat-ui/static/` rebuilt.

## Order of work
1. Commit the failing tests alone (`Add failing test for #112`), then lock tests.
2. `annotate()` resend. `scripts/verify.sh`.
3. `PanelHistory`: expanded default, collapse toggle, panel-only scroll.
   `scripts/verify.sh --all`.
4. Unlock, `npm run build`, review against REVIEW.md.

## Risks
- **Two verdict events where consumers expect one.** Panels replace the card on each
  event. `diagnose_plant_mcp` keeps the last verdict event it sees
  (`server.py:120`), so it gets the complete block too: an improvement for the
  enterprise view, which had the same bug. `session_store.extract_status_single`
  parses the final text itself. The existing test
  `test_only_one_verdict_and_every_event_passes_through` still holds: identical
  blocks don't trigger a resend.
- **A later block flips a card's status.** Prevented: only an extension of the sent
  block is resent. `test_a_later_different_block_does_not_replace_the_first` guards it.
- **Long panels.** Fully shown turns make panels longer; the scroll area already
  scrolls, and each turn can collapse.
- **Scroll math without layout in tests.** jsdom has no layout, so the tests assert
  that nothing outside the panel scrolls (`scrollIntoView` never called). Where the
  question lands is a browser check.

## Rejected alternatives
- **Wait for fieldworks-core#52 and bump the pin**: fixes the cause, but cards stay
  wrong until a core release, and any host on an older core keeps the bug. The
  resend makes the host correct either way. The core fix still goes upstream.
- **Hold the verdict until "done"**: simplest, but it breaks the leading-SUMMARY
  behavior `annotate()` exists for (a Region/Enterprise card appears minutes early).
- **`scrollIntoView({ block: 'nearest' })`**: still scrolls ancestors.

## Changes from #107's tests
- "starts the next conversation with its earlier turns collapsed" becomes "…shown
  again": it guards the same reset under the new default. Rewritten in the
  failing-test commit, before the lock, because the decision changed, not the code.

## Proof
- `tests/test_verdict.py::test_findings_cut_at_a_chunk_boundary_is_resent_complete`
  passes (fails today: the only verdict has `points: []`).
- `tests/test_verdict.py::test_a_later_different_block_does_not_replace_the_first`
  and the existing annotate tests pass.
- `PanelTranscript.test.ts`: "shows an earlier turn's full analysis by default",
  "collapses an earlier turn to its card on request", "starts the next conversation
  with its earlier turns shown again", "never scrolls the page or canvas to reach a
  follow-up" pass (all fail today); the four #107 tests still pass.
- `scripts/verify.sh --all` ends with `VERIFY OK`.
- Manual, in a browser: diagnose a node and ask two follow-ups. Every card shows its
  observations, earlier analysis is visible, and after each follow-up the previous
  card sits above the new question with the canvas unmoved. Check floating and pinned.

## Changes during build
- Scroll target changed: the plan put the previous card at the top of the view. With earlier turns now fully shown, a long previous analysis would push the new question and its answer out of view. Instead the question lands 40% down the panel's own scroll area (`QUESTION_AT`), with the end of the previous turn above it and room below for the answer. Still only `.panel-scroll` moves; the jsdom test checks nothing else scrolls, and the landing spot is a browser check.
- A collapsed turn without a verdict card shows a three-line preview of its text rather than nothing, so it never disappears entirely.
- `vi.fn()` in the new scroll test got a type parameter (`vi.fn<Element["scrollIntoView"]>()`) after unlocking, to satisfy oxlint. No change to what it asserts.
- `chat-ui/static/` rebuilt.
- Card points render inline markdown (`renderInline`: code, bold, italic, escaped first), so `**Flow**` no longer shows its asterisks. Applied to the live card in Node/Area/Plant panels and to earlier turns' cards.
- A block with more than 6 points shows the first 4 and a "Show all N ↓" button (`utils/points.ts`). Added after a real session (217) put its whole answer inside FINDINGS, with a free-text status and nested bullets, and the parser accepted it: 17 points filled the card. The parser side is fieldworks-core#53; the cap keeps the panel readable either way.
- Earlier turns' cards got the live card's list styling (a global reset had removed their markers).
- Browser check done with `scripts/ui-check.mjs`, which replays recorded streams (`scripts/ui-fixtures/`, built by running the real `annotate()` over markdown answers): well-formed answer + two follow-ups, and the session-217-shaped answer + a follow-up. A live run (session 222) confirmed the chunk-boundary resend: the first verdict had 0 points, the resend had 5.
