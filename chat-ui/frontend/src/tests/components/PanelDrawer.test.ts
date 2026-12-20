import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, fireEvent, cleanup } from '@testing-library/vue'
import { flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h } from 'vue'
import NodePanel from '@/components/panels/NodePanel.vue'
import AreaPanel from '@/components/panels/AreaPanel.vue'
import { useUIStore } from '@/stores/ui'

// gh-101: a pinned panel renders in the right-side drawer, not on the canvas.
// The harness mirrors App.vue's layout: the canvas and the drawer are siblings.
const Layout = defineComponent({
  setup() {
    const ui = useUIStore()
    return () =>
      h('div', [
        h('div', { id: 'topo-canvas', onClick: () => ui.canvasClicked() }, [
          h(NodePanel),
          h(AreaPanel),
        ]),
        h('aside', { id: 'panel-drawer' }),
      ])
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

async function renderLayout({ pinned }: { pinned: boolean }) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const ui = useUIStore()
  if (pinned) ui.togglePanelPin()
  const result = render(Layout, { global: { plugins: [pinia] } })
  await flushPromises()
  return { ui, ...result }
}

const drawer = () => document.getElementById('panel-drawer')!
const canvas = () => document.getElementById('topo-canvas')!

describe('pinned panel drawer (gh-101)', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage())
    // Ends each diagnostic stream at once, so the follow-up input is enabled.
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503 }))
  })
  afterEach(() => { cleanup(); vi.unstubAllGlobals() })

  it('renders panels on the canvas when unpinned', async () => {
    await renderLayout({ pinned: false })
    expect(canvas().querySelector('#node-panel')).not.toBeNull()
    expect(drawer().querySelector('#node-panel')).toBeNull()
  })

  it('renders the open panel in the drawer when pinned', async () => {
    const { ui } = await renderLayout({ pinned: true })
    ui.setActiveNode('UV_01')
    await flushPromises()
    const panel = drawer().querySelector('#node-panel')
    expect(panel).not.toBeNull()
    expect(panel?.classList.contains('docked')).toBe(true)
    expect(canvas().querySelector('#node-panel')).toBeNull()
  })

  it('switches the drawer to another node on click', async () => {
    const { ui } = await renderLayout({ pinned: true })
    ui.setActiveNode('UV_01')
    await flushPromises()
    ui.setActiveNode('RawWater_01')
    await flushPromises()
    expect(drawer().querySelector('.panel-title')?.textContent).toBe('RawWater_01')
  })

  it('keeps the pinned panel open on a canvas click', async () => {
    const { ui } = await renderLayout({ pinned: true })
    ui.setActiveNode('UV_01')
    await flushPromises()
    await fireEvent.click(canvas())
    expect(ui.activePanel).toBe('node')
    expect(drawer().querySelector('#node-panel')?.classList.contains('visible')).toBe(true)
  })

  it('keeps the conversation when pinned mid-way', async () => {
    const { ui } = await renderLayout({ pinned: false })
    ui.setActiveNode('UV_01')
    await flushPromises()
    const input = canvas().querySelector<HTMLInputElement>('#node-panel .panel-input')!
    await fireEvent.update(input, 'what about the lamp hours?')

    await fireEvent.click(canvas().querySelector('#node-panel .pin-button')!)
    await flushPromises()

    const moved = drawer().querySelector<HTMLInputElement>('#node-panel .panel-input')
    expect(moved?.value).toBe('what about the lamp hours?')
    // Same component instance: the diagnosis wasn't restarted by the move.
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(1)
  })

  it('pins the area panel too', async () => {
    const { ui } = await renderLayout({ pinned: true })
    ui.setActiveArea('Treatment')
    await flushPromises()
    expect(drawer().querySelector('#area-panel')?.classList.contains('visible')).toBe(true)
  })
})
