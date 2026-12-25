#!/usr/bin/env node
// Drive the running chat-ui in headless Chromium: open a node panel, take its
// turns, and save a screenshot of the panel after each turn. For checking UI
// changes in a real browser before calling them done (CLAUDE.md, Testing).
//
//   node scripts/ui-check.mjs --fixtures well-formed,follow-up --ask "is flow still dropping?"
//   node scripts/ui-check.mjs --live --node UV_01 --ask "and power?" --pinned
//   node scripts/ui-check.mjs --node UV_01 --ask "and power?" --via RawWater_01
//
// Fixture mode (default) answers /api/chat with recorded streams from
// scripts/ui-fixtures/fixtures/<name>.sse, one per turn: no model calls, same
// result every run. Rebuild them with scripts/ui-fixtures/make_fixtures.py.
// --live lets each turn reach the real backend: a real diagnosis, real model
// cost, and a session in metrics.db and the audit log. Its streams are saved.
//
// Needs the stack running (./start.sh). Reads WATERWORKS_API_TOKEN from .env,
// never prints it. Output: logs/ui-check/<timestamp>/turnN.png (whole panel)
// and turnN-top.png (scrolled to the top).
//
// --via <node> (gh-110): after the last turn, open that node and come back.
// Fails if coming back sends a request; saves via.png and return.png. In
// fixture mode the detour is answered with the first fixture.
//
// Token checks (gh-109), for a stack with the token gate on:
//   --bare       load /?token=… once, then reload the bare URL and take the
//                turns there. Fails if the token stays in the address bar or
//                any /api/ call returns 401.
//   --bad-token  store a wrong token, load the bare URL, and screenshot the
//                token prompt (token-prompt.png). No turns.
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseArgs } from 'node:util'

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const require = createRequire(path.join(repo, 'chat-ui/frontend/package.json'))
const { chromium } = require('@playwright/test')

const { values: opt } = parseArgs({
  options: {
    url: { type: 'string', default: 'http://localhost:8080' },
    node: { type: 'string', default: 'RawWater_01' },
    fixtures: { type: 'string', default: 'well-formed,follow-up' },
    live: { type: 'boolean', default: false },
    ask: { type: 'string', multiple: true, default: [] },
    pinned: { type: 'boolean', default: false },
    via: { type: 'string' },
    bare: { type: 'boolean', default: false },
    'bad-token': { type: 'boolean', default: false },
    out: { type: 'string' },
  },
})

const out = opt.out ?? path.join(repo, 'logs/ui-check', new Date().toISOString().replace(/[:.]/g, '-'))
fs.mkdirSync(out, { recursive: true })
const log = (m) => console.log(new Date().toISOString().slice(11, 19), m)

const env = fs.existsSync(path.join(repo, '.env')) ? fs.readFileSync(path.join(repo, '.env'), 'utf8') : ''
const token = (env.match(/^WATERWORKS_API_TOKEN=(.*)$/m) || [])[1]?.trim().replace(/^["']|["']$/g, '') ?? ''

const fixtureDir = path.join(repo, 'scripts/ui-fixtures/fixtures')
const fixtures = opt.live ? [] : opt.fixtures.split(',').map((n) => {
  const file = path.join(fixtureDir, `${n.trim()}.sse`)
  if (!fs.existsSync(file)) throw new Error(`no fixture ${file}; run make_fixtures.py`)
  return fs.readFileSync(file, 'utf8')
})
const turns = 1 + opt.ask.length
if (!opt.live && fixtures.length < turns) throw new Error(`${turns} turns need ${turns} fixtures, got ${fixtures.length}`)

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } })
page.setDefaultTimeout(20_000)
page.on('pageerror', (e) => log(`page error: ${e.message}`))

await page.addInitScript((pinned) => {
  localStorage.setItem('waterworks.panelPinned', pinned ? '1' : '0')
  // Copy each /api/chat stream as the page reads it: CDP can't return a
  // streamed body.
  window.__chat = []
  const orig = window.fetch
  window.fetch = async (...args) => {
    const resp = await orig(...args)
    const url = String(args[0]?.url ?? args[0])
    if (!url.includes('/api/chat') || !resp.body) return resp
    const [a, b] = resp.body.tee()
    const i = window.__chat.push({ text: '', done: false }) - 1
    ;(async () => {
      const r = b.getReader()
      const d = new TextDecoder()
      for (;;) {
        const { done, value } = await r.read()
        if (done) break
        window.__chat[i].text += d.decode(value, { stream: true })
      }
      window.__chat[i].done = true
    })()
    return new Response(a, { status: resp.status, statusText: resp.statusText, headers: resp.headers })
  }
}, opt.pinned)

if (!opt.live) {
  let served = 0
  await page.route('**/api/chat', (route) =>
    route.fulfill({ status: 200, contentType: 'text/event-stream', body: fixtures[served++] ?? fixtures[0] }))
}

// Gated routes the page calls on every load: a 200 from each after the bare
// reload shows the stored token was sent, not merely that nothing was asked.
const GATED_ON_LOAD = ['/api/insight/node-states', '/api/alerts/recent']
const refused = []
const answered = new Set()
page.on('response', (r) => {
  if (!r.url().includes('/api/')) return
  const p = new URL(r.url()).pathname
  if (r.status() === 401) refused.push(p)
  else if (r.ok()) answered.add(p)
})
const tokenInUrl = () => new URL(page.url()).searchParams.has('token')

if (opt['bad-token']) {
  // Stored before the page's own scripts run; the bare URL embeds no token.
  await page.addInitScript(() => localStorage.setItem('waterworks.apiToken', 'not-the-token'))
  await page.goto(`${opt.url}/`)
  await page.locator('.token-prompt').waitFor()
  await page.screenshot({ path: path.join(out, 'token-prompt.png'), clip: { x: 0, y: 0, width: 1600, height: 160 } })
  log(`prompt: "${await page.locator('.token-message').innerText()}"; 401s: ${refused.length}`)
  await browser.close()
  log(`screenshot in ${path.relative(repo, out)}`)
  process.exit(0)
}

await page.goto(`${opt.url}/?token=${encodeURIComponent(token)}`)
if (opt.bare) {
  if (tokenInUrl()) throw new Error('token still in the address bar after the ?token= load')
  await page.waitForTimeout(1000)
  refused.length = 0
  answered.clear()
  await page.goto(`${opt.url}/`)
  log('reloaded the bare URL')
}
log(`loaded ${opt.url} (${opt.live ? 'live' : `fixtures: ${opt.fixtures}`}${opt.pinned ? ', pinned' : ''})`)

for (let n = 1; n <= turns; n++) {
  if (n === 1) {
    await page.locator(`[data-id="${opt.node}"]`).first().click()
  } else {
    await page.locator('#node-panel .panel-input').fill(opt.ask[n - 2])
    await page.locator('#node-panel .panel-send').click()
  }
  await page.waitForFunction((k) => window.__chat[k]?.done, n - 1, { timeout: 300_000 })
  if (opt.live) fs.writeFileSync(path.join(out, `turn${n}.sse`), await page.evaluate((k) => window.__chat[k].text, n - 1))
  await page.locator('#node-panel .panel-status.done').waitFor({ timeout: 60_000 })
  await page.waitForTimeout(600) // let the follow-up scroll settle
  await page.locator('#node-panel').screenshot({ path: path.join(out, `turn${n}.png`) })
  await page.locator('#node-panel .panel-scroll').evaluate((el) => { el.scrollTop = 0 })
  await page.locator('#node-panel').screenshot({ path: path.join(out, `turn${n}-top.png`) })
  log(`turn ${n} done`)
}

if (opt.via) {
  const chats = () => page.evaluate(() => window.__chat.length)
  // Dispatched, not clicked: a floating panel can cover the other node.
  const open = (id) => page.locator(`[data-id="${id}"]`).first().dispatchEvent('click')
  const shot = (name) => page.locator('#node-panel').screenshot({ path: path.join(out, `${name}.png`) })
  await open(opt.via)
  await page.waitForFunction((k) => window.__chat[k]?.done, turns, { timeout: 300_000 })
  await page.locator('#node-panel .panel-status.done').waitFor({ timeout: 60_000 })
  await shot('via')
  const before = await chats()
  await open(opt.node)
  await page.waitForTimeout(1000)
  await shot('return')
  if (await chats() !== before) throw new Error(`returning to ${opt.node} sent a new request`)
  log(`${opt.node} → ${opt.via} → ${opt.node}: kept, no new request`)
}

const leaked = opt.bare && tokenInUrl()
await browser.close()
log(`screenshots in ${path.relative(repo, out)}`)
if (opt.bare) {
  if (leaked) throw new Error('token in the address bar')
  if (refused.length) throw new Error(`401 after the bare reload: ${[...new Set(refused)].join(', ')}`)
  const unanswered = GATED_ON_LOAD.filter((p) => !answered.has(p))
  if (unanswered.length) throw new Error(`no 200 after the bare reload from ${unanswered.join(', ')}`)
  log(`bare reload: no token in the address bar, no 401s, 200 from ${GATED_ON_LOAD.join(' and ')}`)
}
