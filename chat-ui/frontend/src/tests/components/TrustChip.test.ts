import { describe, it, expect, afterEach } from 'vitest'
import { render, cleanup } from '@testing-library/vue'
import { createPinia, setActivePinia } from 'pinia'
import TrustChip from '@/components/header/TrustChip.vue'
import { useUIStore } from '@/stores/ui'

function renderChip(mode: string, configured = mode) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const ui = useUIStore()
  ui.trustMode = mode
  ui.configuredTrustMode = configured
  return render(TrustChip, { global: { plugins: [pinia] } }).container.querySelector('.trust-chip')
}

describe('TrustChip', () => {
  afterEach(() => cleanup())

  it('shows the mode in force', () => {
    const chip = renderChip('ADVISORY')
    expect(chip?.textContent?.trim()).toBe('Advisory')
    expect(chip?.getAttribute('title')).toContain('only recommend')
    expect(chip?.classList.contains('unsupported')).toBe(false)
  })

  it('says when the configured mode is not supported', () => {
    const chip = renderChip('SUPERVISED', 'AUTONOMOUS')
    expect(chip?.textContent?.trim()).toBe('Supervised · Autonomous not supported')
    expect(chip?.getAttribute('title')).toContain('only after an operator approves')
    expect(chip?.classList.contains('unsupported')).toBe(true)
  })

  it('shows nothing until the backend has answered', () => {
    expect(renderChip('')).toBeNull()
  })
})
