# Mobile page and Web Push

How the read-only phone page (`/mobile/`, gh-6) and its notifications (gh-80)
work. To set them up on a phone, see README's
[Mobile page](../README.md#mobile-page) section.

## The page

`chat-ui/mobile/` is hand-written vanilla JS with no build step: edit it in
place, and bump `CACHE` in `sw.js` whenever a shell file changes, or installed
copies keep serving the old one.

It is **read-only**. Nothing on it approves actions or resolves reviews; a
proposal shows as "awaiting approval on the desktop" until its
`action_decision` arrives. In `ADVISORY` trust mode nothing waits: the last 20
recommendations are listed under "Recommended" instead.

**Token.** Open `/mobile/?token=<WATERWORKS_API_TOKEN>` once; the page keeps
the token in localStorage and strips it from the URL. An iOS homescreen
install gets its own storage, so it asks for the token once more through a
form. The desktop page keeps it the same way under the same key
(`waterworks.apiToken`; `tests/test_mobile.py` checks they match), so on one
browser a token stored by either page serves both.

**What it reads** (all gated by the token):

- `GET /api/reviews`: `insights.list_pending`, straight from `insight_reviews`.
- `/api/events`: the live SSE stream, gated since gh-78. The page's
  `EventSource` sends `?token=`; the desktop sends the bearer header. Alarms
  flow only while reactive mode is on. A queued review is broadcast as
  `insight_review_created`.
- `GET /api/alerts/recent`: `chat-ui/recent_alerts.py`, an in-memory buffer
  of the last 50 alarms, proposals still awaiting approval and the last 20
  recommendations, fed by `broadcast_alert`, so a phone that slept or reloaded catches up.

The desktop uses the same buffer: each time its stream connects or
reconnects it loads `pending_actions` into the approval dialog (gh-81), and it
closes a dialog when another client or the timeout settles it.

## Other plants

With the enterprise layer running, a row of plant chips under the header
(gh-79, from `/api/sites`) links to each other plant's own `/mobile/`. The link
is a full navigation, never a cross-origin call, with `chat_ui_url`'s
`localhost` swapped for the host the phone used, as SiteNav does. Each plant is
its own origin, so it asks for its own token the first time.

In an iOS homescreen app, a link to another plant opens in an in-app Safari
sheet, because the app is tied to one origin. Add a homescreen icon per plant
to keep each one full-screen.

## Web Push

`chat-ui/push.py` wakes the installed page for three events: a critical
alarm, a control action awaiting approval (sent with a 300 s TTL, matching
the approval timeout; in `ADVISORY` a recommendation, 3600 s) and a newly queued review. `broadcast_alert()` passes
every event to `push.notify()`, which picks those three, does nothing without
subscribers, and sends from the default executor because `pywebpush` blocks.
A subscription the push service reports gone (404/410) is dropped.

Routes, all gated:

- `GET /api/push/key`: 503, naming what to configure, until `VAPID_SUBJECT`
  is set. It must be `mailto:<address>` or a bare `https://<host>`; py_vapid
  and Apple refuse a path.
- `POST /api/push/subscribe`, `POST /api/push/unsubscribe`.

The VAPID key pair is generated on first use at `VAPID_KEY_PATH` (default
`chat-ui/vapid_private.pem`, mode 600, gitignored). Subscriptions live in
`metrics.db`'s `push_subscriptions` table.

**Secure context.** Over `http://<lan-ip>` the service worker never
registers, and iOS (16.4+) also needs the homescreen install. Put Tailscale
Serve in front of chat-ui: enable MagicDNS and HTTPS certificates in the
tailnet admin, run `tailscale up` once and `tailscale serve --bg 8080`, and
set `WATERWORKS_REQUIRE_TOKEN=1` in `.env`. Serve reaches chat-ui on
loopback, which would otherwise switch the token gate off for the whole
tailnet. On the iPhone, with the Tailscale app connected, open
`https://<machine>.<tailnet>.ts.net/mobile/?token=…`, Add to Home Screen, open
it from there and tap Enable notifications.

**Known limit.** Plant chips link to each plant's `chat_ui_url` port over
`http`, so under Serve another plant needs its own
`tailscale serve --https=<port> <plant port>` before its chip works.
