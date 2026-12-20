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
})
