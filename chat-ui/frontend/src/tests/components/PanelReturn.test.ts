import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, fireEvent, cleanup } from '@testing-library/vue'
import { flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h } from 'vue'
import AreaPanel from '@/components/panels/AreaPanel.vue'
import NodePanel from '@/components/panels/NodePanel.vue'
import PlantPanel from '@/components/panels/PlantPanel.vue'
import { useAlarmStore } from '@/stores/alarm'
import { useUIStore } from '@/stores/ui'

// gh-110: returning to a node, area or plant level within a page load shows
// its earlier conversation instead of paying for a fresh diagnosis.

const encode = (events: object[]) =>
  new TextEncoder().encode(events.map(e => `data: ${JSON.stringify(e)}\n\n`).join(''))

/** A complete answer. */
const answer = (text: string) => () => ({
  ok: true, status: 200,
  body: new ReadableStream({
    start(c) { c.enqueue(encode([{ type: 'text', text }, { type: 'done' }])); c.close() },
  }),
})

/** An answer that starts and never finishes; stopping it fails the read, as a
 *  real fetch does. */
const unfinished = (text: string) => (signal: AbortSignal) => ({
  ok: true, status: 200,
  body: new ReadableStream({
    start(c) {
      c.enqueue(encode([{ type: 'text', text }]))
      signal.addEventListener('abort', () => c.error(new DOMException('stopped', 'AbortError')))
    },
  }),
})

const refused = () => ({ ok: false, status: 503, body: null })

type Reply = (signal: AbortSignal) => unknown
let replies: Reply[] = []
let requests: { messages: { role: string; content: string }[]; mode: string }[] = []

const Layout = defineComponent({
  setup: () => () => h('div', [
    h('div', { id: 'topo-canvas' }, [h(NodePanel), h(AreaPanel), h(PlantPanel)]),
    h('aside', { id: 'panel-drawer' }),
  ]),
})

async function mount(...script: Reply[]) {
  replies = script
  const pinia = createPinia()
  setActivePinia(pinia)
  render(Layout, { global: { plugins: [pinia] } })
  await flushPromises()
  return useUIStore()
}

const panel = (id = 'node') => document.getElementById(`${id}-panel`)!
const text = (id = 'node') => panel(id).textContent ?? ''
const input = () => panel().querySelector<HTMLInputElement>('.panel-input')!

async function go(action: () => void) {
  action()
  await flushPromises()
}

async function ask(question: string) {
  await fireEvent.update(input(), question)
  await fireEvent.click(panel().querySelector('.panel-send')!)
  await flushPromises()
}

const alarm = (nodeId: string, severity: 'warning' | 'critical' = 'warning') => useAlarmStore().addAlarm({
  id: `${nodeId}_FlowRate`, nodeId, severity, message: 'FlowRate', timestamp: 'just now',
})

describe('returning to a panel target (gh-110)', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(1_000_000)
    requests = []
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {}, removeItem: () => {} })
    vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
      requests.push(JSON.parse(String(init.body)))
      return replies.shift()!(init.signal!)
    }))
  })
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

  const later = (ms = 1000) => vi.setSystemTime(Date.now() + ms)

  it('shows the earlier turns again without a request, and can go on from them', async () => {
    const ui = await mount(answer('UV first.'), answer('UV second.'), answer('Pump.'), answer('UV third.'))
    await go(() => ui.setActiveNode('UV_01'))
    await ask('and power?')
    await go(() => ui.setActiveNode('RawWater_01'))
    expect(text()).not.toContain('UV first.')

    await go(() => ui.setActiveNode('UV_01'))
    expect(requests).toHaveLength(3)
    for (const t of ['UV first.', 'and power?', 'UV second.']) expect(text()).toContain(t)
    expect(text()).not.toContain('Pump.')

    await ask('and flow?')
    expect(requests[3]!.messages.map(m => m.content).slice(1)).toEqual(
      ['UV first.', 'and power?', 'UV second.', 'and flow?'])
  })

  it('resumes a panel that was closed', async () => {
    const ui = await mount(answer('UV first.'))
    await go(() => ui.setActiveNode('UV_01'))
    await go(() => ui.dismissPanels())
    await go(() => ui.setActiveNode('UV_01'))
    expect(requests).toHaveLength(1)
    expect(text()).toContain('UV first.')
  })

  it('diagnoses again after a new alarm on that node, but not on another', async () => {
    const ui = await mount(answer('UV first.'), answer('Pump.'), answer('UV again.'))
    await go(() => ui.setActiveNode('UV_01'))
    await go(() => ui.setActiveNode('RawWater_01'))
    later()
    alarm('Clarifier_01')
    await go(() => ui.setActiveNode('UV_01'))
    expect(requests).toHaveLength(2)

    await go(() => ui.setActiveNode('RawWater_01'))
    later()
    alarm('UV_01')
    await go(() => ui.setActiveNode('UV_01'))
    expect(requests).toHaveLength(3)
    expect(text()).toContain('UV again.')
    expect(text()).not.toContain('UV first.')
  })

  it('counts a raised severity and an acknowledged alarm that fires again, not a repeat', async () => {
    const ui = await mount(answer('1.'), answer('2.'), answer('3.'))
    const revisit = async () => {
      await go(() => ui.dismissPanels())
      await go(() => ui.setActiveNode('UV_01'))
    }
    alarm('UV_01')
    later()
    await revisit()
    later()
    alarm('UV_01') // still standing
    await revisit()
    expect(requests).toHaveLength(1)

    alarm('UV_01', 'critical')
    later()
    await revisit()
    expect(requests).toHaveLength(2)

    useAlarmStore().acknowledge('UV_01_FlowRate')
    later()
    alarm('UV_01', 'critical')
    await revisit()
    expect(requests).toHaveLength(3)
  })

  it('starts fresh on "Diagnose again"', async () => {
    const ui = await mount(answer('UV first.'), answer('UV second.'), answer('UV fresh.'))
    await go(() => ui.setActiveNode('UV_01'))
    await ask('and power?')
    await fireEvent.click(panel().querySelector('.again-button')!)
    await flushPromises()
    expect(requests[2]!.messages).toHaveLength(1)
    expect(requests[2]!.messages[0]!.content).toContain('Please diagnose UV_01')
    expect(text()).toContain('UV fresh.')
    expect(text()).not.toContain('UV first.')
  })

  it('restarts a first diagnosis that was interrupted', async () => {
    const ui = await mount(unfinished('UV part'), answer('Pump.'), answer('UV whole.'))
    await go(() => ui.setActiveNode('UV_01'))
    await go(() => ui.setActiveNode('RawWater_01'))
    expect(text()).toContain('Pump.')
    expect(text()).not.toContain('UV part')
    await go(() => ui.setActiveNode('UV_01'))
    expect(text()).toContain('UV whole.')
    expect(text()).not.toContain('UV part')
  })

  it('brings back the last finished turn and the interrupted question', async () => {
    const ui = await mount(answer('UV first.'), unfinished('UV part'), answer('Pump.'), answer('UV retry.'))
    await go(() => ui.setActiveNode('UV_01'))
    await ask('and power?')
    await go(() => ui.setActiveNode('RawWater_01'))
    expect(input().value).toBe('')

    await go(() => ui.setActiveNode('UV_01'))
    expect(requests).toHaveLength(3)
    expect(text()).toContain('UV first.')
    expect(text()).not.toContain('UV part')
    expect(input().value).toBe('and power?')

    await fireEvent.click(panel().querySelector('.panel-send')!)
    await flushPromises()
    expect(requests[3]!.messages.map(m => m.content).slice(1)).toEqual(['UV first.', 'and power?'])
  })

  it('retries a first diagnosis that failed', async () => {
    const ui = await mount(refused, answer('Pump.'), answer('UV whole.'))
    await go(() => ui.setActiveNode('UV_01'))
    expect(text()).toContain('Error 503')
    await go(() => ui.setActiveNode('RawWater_01'))
    await go(() => ui.setActiveNode('UV_01'))
    expect(text()).toContain('UV whole.')
  })

  it('keeps areas apart, and an alarm on a node makes its area stale', async () => {
    const ui = await mount(answer('Intake.'), answer('Treatment.'), answer('Intake again.'))
    await go(() => ui.setActiveArea('Intake'))
    await go(() => ui.setActiveArea('Treatment'))
    await go(() => ui.setActiveArea('Intake'))
    expect(requests).toHaveLength(2)
    expect(text('area')).toContain('Intake.')

    await go(() => ui.dismissPanels())
    later()
    alarm('RawWater_02')
    await go(() => ui.setActiveArea('Treatment'))
    expect(requests).toHaveLength(2)
    await go(() => ui.setActiveArea('Intake'))
    expect(text('area')).toContain('Intake again.')
  })

  it('holds plant and region apart while the panel stays open', async () => {
    const ui = await mount(answer('Plant.'), answer('Region.'))
    await go(() => ui.openPlantPanel())
    await go(() => ui.openCrumbPanel('region'))
    expect(requests.map(r => r.mode)).toEqual(['single', 'enterprise'])
    expect(text('plant')).toContain('Region.')
    expect(text('plant')).not.toContain('Plant.')

    // This page never hears of other plants' alarms, so region stays kept.
    later()
    await go(() => ui.dismissPanels())
    alarm('UV_01')
    await go(() => ui.openCrumbPanel('region'))
    expect(requests).toHaveLength(2)
  })

  it('shows how old the answer is, and keeps it current', async () => {
    const ui = await mount(answer('UV first.'))
    await go(() => ui.setActiveNode('UV_01'))
    expect(text()).toContain('just now')
    await go(() => { vi.advanceTimersByTime(12 * 60_000) })
    expect(text()).toContain('12 min ago')
  })
})
