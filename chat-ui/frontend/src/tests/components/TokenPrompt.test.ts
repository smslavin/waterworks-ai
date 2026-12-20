// gh-109: a missing or refused API token shows a form to enter one, rather
// than leaving every gated call quietly failing.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/vue'

const TOKEN_KEY = 'waterworks.apiToken'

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

// Fresh modules per test: the prompt and lib/api share one tokenProblem.
async function setup() {
  vi.resetModules()
  const api = await import('@/lib/api')
  const { default: TokenPrompt } = await import('@/components/TokenPrompt.vue')
  render(TokenPrompt)
  return api
}

async function refuse(api: typeof import('@/lib/api')) {
  vi.mocked(fetch).mockResolvedValueOnce(new Response('{}', { status: 401 }))
  await api.authFetch('/api/chat')
}

let reload: ReturnType<typeof vi.fn<() => void>>

beforeEach(() => {
  vi.stubGlobal('localStorage', memoryStorage())
  vi.stubGlobal('fetch', vi.fn<typeof fetch>(async () => new Response('{}', { status: 200 })))
  reload = vi.fn<() => void>()
  vi.stubGlobal('location', { ...window.location, reload })
  document.head.innerHTML = '<meta name="api-token" content="">'
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  document.head.innerHTML = ''
})

describe('TokenPrompt (gh-109)', () => {
  it('stays hidden until a call is refused', async () => {
    const api = await setup()
    await api.authFetch('/api/chat')
    expect(screen.queryByLabelText('API token')).toBeNull()
  })

  it('asks for the token when none was sent', async () => {
    const api = await setup()
    await refuse(api)
    expect(await screen.findByText('Needs the API token.')).toBeTruthy()
    expect(screen.getByLabelText('API token')).toBeTruthy()
  })

  it('says a stored token was refused', async () => {
    localStorage.setItem(TOKEN_KEY, 'wrong')
    const api = await setup()
    await refuse(api)
    expect(await screen.findByText('That token was refused.')).toBeTruthy()
  })

  it('saves the entered token and reloads the page', async () => {
    const api = await setup()
    await refuse(api)
    await fireEvent.update(await screen.findByLabelText('API token'), ' fresh ')
    await fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(localStorage.getItem(TOKEN_KEY)).toBe('fresh')
    expect(reload).toHaveBeenCalled()
  })
})
