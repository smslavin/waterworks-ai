# Plan: Desktop page keeps the API token across reloads

Issue: #109 · Status: done · Accepted: 2026-12-20

## Intent
With the token gate on, the desktop page works only when opened as `/?token=…`. A reload of the bare URL gets an empty `<meta name="api-token">`, and every gated call fails with 401. After one `?token=` load, the page should keep working across bare reloads, the token should leave the address bar, and a refused token should show a way to enter a new one.

## How the desktop gets its token today
- `index()` (`backend.py:154`) embeds the token in `<meta name="api-token">` only when the request presented a valid one. In the loopback default it always embeds `auth.token()`. That behavior stays.
- Every desktop call that needs the token goes through `lib/api.ts`'s `apiToken()`, which reads the meta tag:
  - `authFetch` (chat, approvals, insights, node states)
  - the `/api/events` stream, which `useReactive` opens with `authFetch`
  - `IconStrip`'s `openGated()`, which passes `?token=` when it opens `/audit` and `/metrics` in a new tab.

  So the fix belongs in `lib/api.ts`, and no call site needs to change.
- The mobile page (`mobile/app.js`) stores the token under localStorage key `waterworks.apiToken` and strips `?token=` from the URL. Its form appears when a call returns 401. Desktop and mobile share an origin, so they also share localStorage.

## Files that change
- `chat-ui/frontend/src/lib/api.ts`:
  - **Resolving the token.** `apiToken()` returns the meta token when it is non-empty, otherwise the stored one. It still reads the meta tag on every call, so existing tests that set the tag mid-test keep working.
  - **At module load:** a non-empty meta token is written to `waterworks.apiToken`, overwriting a stale one. The server vouched for it: it echoes back only a valid token, or its own in loopback. Then `token` is removed from the address bar with `history.replaceState`, keeping the other parameters and the hash. Storage errors (private mode) fall back to a token held in memory, as on mobile.
  - **Refused token:** `authFetch` sets an exported `tokenRefused` ref when a response is 401.
  - **New `saveToken(value)`:** stores the value, for the form.
- `chat-ui/frontend/src/components/TokenPrompt.vue` (new): a bar across the top of the page. It shows when `tokenRefused` is set, with the text "Needs the API token." if nothing is stored, or "That token was refused." if a stored token was rejected. It has a password input and a Save button. Save calls `saveToken()` and then `location.reload()`, so every store loads again with the new token instead of each one retrying on its own.
- `chat-ui/frontend/src/App.vue`: mounts `<TokenPrompt />`.
- `chat-ui/frontend/src/tests/lib/api.test.ts` (new) and `src/tests/components/TokenPrompt.test.ts` (new): the proof tests below.
- `tests/test_mobile.py`: a drift test checking that `mobile/app.js` and `lib/api.ts` use the same storage key string.
- `scripts/ui-check.mjs`:
  - `--bare`: load `/?token=…`, then reload the bare `/`. Fail if the address bar still holds the token or any `/api/` call returns 401.
  - `--bad-token`: store a wrong token, load the bare `/`, and screenshot the prompt.
- `docs/ARCHITECTURE.md` (Network exposure) and `docs/MOBILE.md` (Token): the desktop now keeps the token like mobile does, under the same key.
- `chat-ui/static/`: rebuilt.

## Order of work
1. Write the failing tests. In `api.test.ts`, stub localStorage in memory as `useUIStore.test.ts` does, and use `vi.resetModules()` with a fresh import for each load-time case:
   - "keeps working after a reload without the token": empty meta, token stored, so `authFetch` sends `Bearer <stored>`.
   - "stores the token the server embedded and takes it out of the address bar": meta `secret`, URL `/?token=secret&plant=wtp#x`, then import. The token is stored, and the URL becomes `/?plant=wtp#x`.
   - "prefers the embedded token over a stale stored one."
   - "flags a refused token": a 401 response sets `tokenRefused`.

   In `TokenPrompt.test.ts`:
   - hidden until a call is refused;
   - the message tells "needs" apart from "refused";
   - Save stores the token and reloads.

   Plus the pytest drift test. Run them and confirm that the `api.test.ts` cases fail on their assertions. The `TokenPrompt` tests can fail only because the component doesn't exist yet. Commit `Add failing test for #109`, then lock the tests.
2. `lib/api.ts`. Run vitest.
3. `TokenPrompt.vue` and `App.vue`. Run vitest.
4. Unlock. Add `--bare` and `--bad-token` to `ui-check.mjs` (a script, not a test, but it lives in `scripts/`, so the lock doesn't affect it). Update the docs. Rebuild `chat-ui/static`. Run `scripts/verify.sh --all`.
5. Browser check against the running stack, where `WATERWORKS_REQUIRE_TOKEN=1`: `--bare` with one fixture turn, then `--bad-token`. Look at both screenshots.

## Risks
- **The secret ends up in localStorage.** Any script on this origin can read it. That's the same exposure the mobile page accepted (docs/MOBILE.md), and the page already holds the token in the DOM. In loopback mode the page now stores the token too; that changes nothing there, and it means switching on the gate later just works.
- **A wrong `?token=` doesn't overwrite a good stored token.** `index()` embeds nothing for a wrong token, so the stored one stays in use and the page keeps working. That's the intended outcome, not silent breakage. The address bar is still cleaned.
- **401s from many calls at once.** On load, node states, the event stream and others may all return 401. `tokenRefused` is a single flag, so one bar appears, not a stack of errors.
- **Every 401 counts as a token problem.** On this backend only `auth.require` returns 401 (checked in `auth.py`), so a 401 does mean a missing or refused token.
- **The `/audit` and `/metrics` links** read `apiToken()`, so after a bare reload they get the stored token. `--bare` in the browser check covers this indirectly. Checking those pages directly is part of the manual look in step 5.

## Rejected alternatives
- **One shared JS module for desktop and mobile:** the mobile page has no build step and is a classic script. Sharing a module would mean a Vite alias outside `src/` and turning mobile into a module, which is more coupling than about 30 lines warrant. A drift test on the key catches the one thing that must match.
- **A message telling the operator to reopen with `?token=`, instead of a form** (the issue's open question): it doesn't help after a token rotation unless the operator edits the URL by hand. It also puts the token back in the address bar and history, which this issue removes. The mobile page already uses a form.
- **A cookie set by `index()`:** the server would then hand out the credential on a request that presented it once. It would also have to decide on HttpOnly, SameSite and expiry, and the gate would need to accept a cookie. All of that is a bigger change to `auth.py`, which says it is "not a login system".
- **Clearing the stored token on a 401:** it would erase what the form shows as "refused" and gives nothing back. The form replaces it instead.

## Proof
- `frontend/src/tests/lib/api.test.ts` and `TokenPrompt.test.ts` fail before the fix and pass after, unedited.
- `tests/test_mobile.py::test_desktop_and_mobile_share_the_token_key` passes.
- `node scripts/ui-check.mjs --bare` against the running stack, with the gate on: no `/api/` call returns 401 after the bare reload, the address bar has no token, and the screenshot shows the panel turn.
- `node scripts/ui-check.mjs --bad-token`: the screenshot shows "That token was refused." with the form.
- `scripts/verify.sh --all` ends with `VERIFY OK`.

## Changes during build
- The flag is `tokenProblem` (`'missing' | 'refused' | null`), not `tokenRefused`. One ref holds both cases, and the prompt's wording comes from it.
- `TokenPrompt.test.ts` got `cleanup()` in its `afterEach` after the lock: each test's form stayed in the document, so the save test found three Save buttons. With the user's go-ahead I unlocked, added that one line, and relocked. No assertion changed.
- `ui-check.mjs --bare` also requires a 200 from `/api/insight/node-states` and `/api/alerts/recent` after the bare reload, so "no 401s" can't pass just because no gated call ran.
- Browser check against the running stack (`WATERWORKS_REQUIRE_TOKEN=1`):
  - `--bare` passed: no token in the address bar, no 401s, and the panel turn rendered.
  - `--bad-token` showed "That token was refused." with the form above the header.
  - A scratch check after a bare reload loaded `/audit` and `/metrics` from the strip buttons with status 200. Those tabs still carry `?token=` in their own address bars, as before; that's out of scope here.
- `scripts/verify.sh --all`: 480 pytest, 251 vitest, `VERIFY OK`.
