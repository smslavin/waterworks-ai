#!/usr/bin/env node
// Drive the running chat-ui in headless Chromium: open a node panel, take its
// turns, and save a screenshot of the panel after each turn. For checking UI
// changes in a real browser before calling them done (CLAUDE.md, Testing).
//
//   node scripts/ui-check.mjs --fixtures well-formed,follow-up --ask "is flow still dropping?"
//   node scripts/ui-check.mjs --live --node UV_01 --ask "and power?" --pinned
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
    route.fulfill({ status: 200, contentType: 'text/event-stream', body: fixtures[served++] }))
}

await page.goto(`${opt.url}/?token=${encodeURIComponent(token)}`)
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

await browser.close()
log(`screenshots in ${path.relative(repo, out)}`)
