import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, fireEvent, cleanup } from '@testing-library/vue'
import { flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h } from 'vue'
import NodePanel from '@/components/panels/NodePanel.vue'
import { useUIStore } from '@/stores/ui'

// gh-107: a follow-up question replaced the previous answer, so an operator
// couldn't scroll back through the conversation. Earlier turns must stay
// visible above the current one.

/** One /api/chat response: text, an optional verdict block, then done. */
function sseResponse(text: string, status?: string) {
  const events: object[] = [{ type: 'text', text }]
  if (status) {
    const block = `FINDINGS:\nStatus: ${status}\nConfidence: 0.9\nKey observations:\n- ${text}`
    events[0] = { type: 'text', text: `${text}\n\n${block}` }
    events.push({
      type: 'verdict', kind: 'findings', status, confidence: 0.9,
      overview: null, points: [text], block,
    })
  }
  events.push({ type: 'done' })
  const body = events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('')
  return {
    ok: true,
    status: 200,
    body: new ReadableStream({
      start(c) { c.enqueue(new TextEncoder().encode(body)); c.close() },
    }),
  }
}

/** A response whose verdict carries the given points, as the backend sends it. */
function sseWithPoints(text: string, points: string[]) {
  const block = `FINDINGS:\nStatus: Normal\nConfidence: 0.8\nKey observations:\n${points.map(p => `- ${p}`).join('\n')}`
  const events = [
    { type: 'text', text: `${text}\n\n${block}` },
    { type: 'verdict', kind: 'findings', status: 'Normal', confidence: 0.8, overview: null, points, block },
    { type: 'done' },
  ]
  const body = events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('')
  return {
    ok: true,
    status: 200,
    body: new ReadableStream({
      start(c) { c.enqueue(new TextEncoder().encode(body)); c.close() },
    }),
  }
}

/** A response whose verdict carries a status note (fieldworks-core 1.8.0). */
function sseWithNote(text: string, note: string | null) {
  const status = note ? `Normal (${note})` : 'Normal'
  const block = `FINDINGS:\nStatus: ${status}\nConfidence: 0.8\nKey observations:\n- Flow in band`
  const events = [
    { type: 'text', text: `${text}\n\n${block}` },
    {
      type: 'verdict', kind: 'findings', status: 'Normal', status_note: note,
      confidence: 0.8, overview: null, points: ['Flow in band'], block,
    },
    { type: 'done' },
  ]
  const body = events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('')
  return {
    ok: true,
    status: 200,
    body: new ReadableStream({
      start(c) { c.enqueue(new TextEncoder().encode(body)); c.close() },
    }),
  }
}

const Layout = defineComponent({
  setup() {
    return () => h('div', [h('div', { id: 'topo-canvas' }, [h(NodePanel)]), h('aside', { id: 'panel-drawer' })])
  },
})

function memoryStorage(): Storage {
  const data = new Map<string, string>()
  return {
    get length() { return data.size },
    clear: () => data.clear(),
    getItem: (k: string) => data.get(k) ?? null,
    key: (i: number) => [...data.keys()][i] ?? null,
    removeItem: (k: string) => { data.delete(k) },
    setItem: (k: string, v: string) => { data.set(k, String(v)) },
  }
}

async function openNode(id: string) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const ui = useUIStore()
  render(Layout, { global: { plugins: [pinia] } })
  await flushPromises()
  ui.setActiveNode(id)
  await flushPromises()
  return ui
}

async function askFollowUp(question: string) {
  const panel = document.getElementById('node-panel')!
  await fireEvent.update(panel.querySelector<HTMLInputElement>('.panel-input')!, question)
  await fireEvent.click(panel.querySelector('.panel-send')!)
  await flushPromises()
}

const panelText = () => document.getElementById('node-panel')!.textContent ?? ''

describe('panel conversation transcript (gh-107)', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage())
  })
  afterEach(() => { cleanup(); vi.unstubAllGlobals() })

  it('keeps the earlier answer visible after a follow-up', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseResponse('Flow is dropping on UV_01.', 'Anomaly Detected'))
      .mockResolvedValueOnce(sseResponse('Flow has stabilized since the last check.')))
    await openNode('UV_01')

    await askFollowUp('is flow still dropping?')

    expect(panelText()).toContain('Flow has stabilized since the last check.')
    expect(panelText()).toContain('Flow is dropping on UV_01.')
  })

  it('shows the operator\'s follow-up question in the transcript', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseResponse('Flow is dropping on UV_01.', 'Anomaly Detected'))
      .mockResolvedValueOnce(sseResponse('Flow has stabilized.')))
    await openNode('UV_01')

    await askFollowUp('is flow still dropping?')

    expect(panelText()).toContain('is flow still dropping?')
  })

  it('keeps every earlier turn across several follow-ups', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseResponse('Turn one answer.', 'Anomaly Detected'))
      .mockResolvedValueOnce(sseResponse('Turn two answer.'))
      .mockResolvedValueOnce(sseResponse('Turn three answer.', 'Normal')))
    await openNode('UV_01')

    await askFollowUp('second question')
    await askFollowUp('third question')

    for (const text of ['Turn one answer.', 'second question', 'Turn two answer.', 'third question', 'Turn three answer.']) {
      expect(panelText()).toContain(text)
    }
  })

  it('starts a fresh conversation when the panel switches node', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseResponse('UV_01 first answer.', 'Anomaly Detected'))
      .mockResolvedValueOnce(sseResponse('UV_01 follow-up answer.'))
      .mockResolvedValueOnce(sseResponse('RawWater_01 answer.', 'Normal')))
    const ui = await openNode('UV_01')
    await askFollowUp('anything else?')

    ui.setActiveNode('RawWater_01')
    await flushPromises()

    expect(panelText()).toContain('RawWater_01 answer.')
    expect(panelText()).not.toContain('UV_01 first answer.')
    expect(panelText()).not.toContain('anything else?')
  })

  // gh-112: earlier turns stay fully shown, as they were when answered.
  it('shows an earlier turn\'s full analysis by default', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseResponse('Flow is dropping on UV_01.', 'Anomaly Detected'))
      .mockResolvedValueOnce(sseResponse('Flow has stabilized.')))
    await openNode('UV_01')
    await askFollowUp('is flow still dropping?')

    const body = document.querySelector('#node-panel .history-turn .history-body')
    expect(body).not.toBeNull()
    expect(body?.classList.contains('preview')).toBe(false)
  })

  it('collapses an earlier turn to its card on request', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseResponse('Flow is dropping on UV_01.', 'Anomaly Detected'))
      .mockResolvedValueOnce(sseResponse('Flow has stabilized.')))
    await openNode('UV_01')
    await askFollowUp('is flow still dropping?')

    const toggle = document.querySelector<HTMLButtonElement>('#node-panel .history-expand')!
    expect(toggle.textContent).toContain('Collapse')
    await fireEvent.click(toggle)
    expect(document.querySelector('#node-panel .history-turn .history-body')).toBeNull()
    expect(document.querySelector('#node-panel .history-card')).not.toBeNull()
  })

  it('starts the next conversation with its earlier turns shown again', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseResponse('UV_01 answer.', 'Anomaly Detected'))
      .mockResolvedValueOnce(sseResponse('UV_01 follow-up.'))
      .mockResolvedValueOnce(sseResponse('RawWater_01 answer.', 'Normal'))
      .mockResolvedValueOnce(sseResponse('RawWater_01 follow-up.')))
    const ui = await openNode('UV_01')
    await askFollowUp('more?')
    await fireEvent.click(document.querySelector('#node-panel .history-expand')!)
    expect(document.querySelector('#node-panel .history-turn .history-body')).toBeNull()

    ui.setActiveNode('RawWater_01')
    await flushPromises()
    await askFollowUp('and here?')

    // Collapsing is per conversation: the new conversation's turn is shown.
    expect(document.querySelector('#node-panel .history-turn .history-body')).not.toBeNull()
  })

  it('never scrolls the page or canvas to reach a follow-up', async () => {
    const scrollIntoView = vi.fn<Element["scrollIntoView"]>()
    Element.prototype.scrollIntoView = scrollIntoView
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseResponse('Flow is dropping on UV_01.', 'Anomaly Detected'))
      .mockResolvedValueOnce(sseResponse('Flow has stabilized.')))
    await openNode('UV_01')
    await askFollowUp('is flow still dropping?')

    // scrollIntoView also scrolls ancestors (the topology canvas, the page).
    // Only the panel's own scroll area may move.
    expect(scrollIntoView).not.toHaveBeenCalled()
    delete (Element.prototype as Partial<Element>).scrollIntoView
  })

  // A model can put its whole answer in the block (fieldworks-core#53): the
  // card must stay a summary and show markdown as formatting, not asterisks.
  it('renders markdown in card points', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseWithPoints('Checked.', ['**Flow** is low', 'Power `43 kW`'])))
    await openNode('UV_01')
    const card = document.querySelector('#node-panel .verdict-card')!
    expect(card.textContent).not.toContain('**')
    expect(card.querySelector('strong')?.textContent).toBe('Flow')
  })

  it('shows only the first few points of a long block until asked', async () => {
    const points = Array.from({ length: 12 }, (_, i) => `Observation ${i + 1}`)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(sseWithPoints('Checked.', points)))
    await openNode('UV_01')
    const items = () => document.querySelectorAll('#node-panel .verdict-card li')
    expect(items().length).toBe(4)
    const more = document.querySelector<HTMLButtonElement>('#node-panel .verdict-card .points-more')!
    expect(more.textContent).toContain('12')
    await fireEvent.click(more)
    expect(items().length).toBe(12)
  })

  it('keeps a short block whole', async () => {
    const points = Array.from({ length: 6 }, (_, i) => `Observation ${i + 1}`)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(sseWithPoints('Checked.', points)))
    await openNode('UV_01')
    expect(document.querySelectorAll('#node-panel .verdict-card li').length).toBe(6)
    expect(document.querySelector('#node-panel .verdict-card .points-more')).toBeNull()
  })

  it('caps and renders points in earlier turns too', async () => {
    const points = Array.from({ length: 10 }, (_, i) => `**Point** ${i + 1}`)
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseWithPoints('Checked.', points))
      .mockResolvedValueOnce(sseResponse('Follow-up answer.')))
    await openNode('UV_01')
    await askFollowUp('and now?')
    const card = document.querySelector('#node-panel .history-card')!
    expect(card.querySelectorAll('li').length).toBe(4)
    expect(card.textContent).not.toContain('**')
  })

  // gh-117: fieldworks-core 1.8.0 moves a qualifier out of the status into
  // status_note; the card used to show it inside the status, so it still must.
  it('shows the status note under the status', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseWithNote('Checked.', 'recovered from an earlier fault episode')))
    await openNode('UV_01')
    const card = document.querySelector('#node-panel .verdict-card')!
    expect(card.querySelector('.verdict-status')?.textContent).toBe('Normal')
    expect(card.querySelector('.status-note')?.textContent).toBe('recovered from an earlier fault episode')
  })

  it('adds no note line when there is none', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(sseWithNote('Checked.', null)))
    await openNode('UV_01')
    expect(document.querySelector('#node-panel .verdict-card .status-note')).toBeNull()
  })

  it('keeps the status note on an earlier turn', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(sseWithNote('Checked.', 'recovered from an earlier fault episode'))
      .mockResolvedValueOnce(sseResponse('Follow-up answer.')))
    await openNode('UV_01')
    await askFollowUp('and now?')
    const card = document.querySelector('#node-panel .history-card')!
    expect(card.querySelector('.status-note')?.textContent).toBe('recovered from an earlier fault episode')
  })
})
