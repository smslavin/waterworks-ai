// gh-109: the desktop page keeps the API token across reloads of the bare URL.
// index() embeds the token only for a request that presented it, so the page
// stores what it was given and strips it from the address bar, like the
// mobile page (docs/MOBILE.md), under the same localStorage key.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const TOKEN_KEY = 'waterworks.apiToken'

// Node's own experimental localStorage shadows jsdom's: use an in-memory one.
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

let fetchMock: ReturnType<typeof vi.fn<typeof fetch>>

// A fresh page load: the meta tag index() served, the URL it was opened at,
// then the module's load-time code runs on import.
async function load(meta: string, url = '/') {
  document.head.innerHTML = `<meta name="api-token" content="${meta}">`
  window.history.replaceState(null, '', url)
  vi.resetModules()
  return import('@/lib/api')
}

function sentToken(): string | null {
  const init = fetchMock.mock.calls.at(-1)![1] as RequestInit
  return new Headers(init.headers).get('Authorization')
}

beforeEach(() => {
  vi.stubGlobal('localStorage', memoryStorage())
  fetchMock = vi.fn<typeof fetch>(async () => new Response('{}', { status: 200 }))
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  document.head.innerHTML = ''
  window.history.replaceState(null, '', '/')
})

describe('API token across reloads (gh-109)', () => {
  it('keeps working after a reload without the token', async () => {
    localStorage.setItem(TOKEN_KEY, 'secret')
    const api = await load('')
    await api.authFetch('/api/chat')
    expect(sentToken()).toBe('Bearer secret')
  })

  it('stores the token the server embedded and takes it out of the address bar', async () => {
    await load('secret', '/?token=secret&plant=wtp#x')
    expect(localStorage.getItem(TOKEN_KEY)).toBe('secret')
    expect(window.location.pathname + window.location.search + window.location.hash)
      .toBe('/?plant=wtp#x')
  })

  it('prefers the embedded token over a stale stored one', async () => {
    localStorage.setItem(TOKEN_KEY, 'old')
    const api = await load('new', '/?token=new')
    await api.authFetch('/api/chat')
    expect(sentToken()).toBe('Bearer new')
    expect(localStorage.getItem(TOKEN_KEY)).toBe('new')
  })

  it('flags a refused token', async () => {
    localStorage.setItem(TOKEN_KEY, 'wrong')
    const api = await load('')
    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 401 }))
    await api.authFetch('/api/chat')
    expect(api.tokenProblem.value).toBe('refused')
  })

  it('flags a missing token', async () => {
    const api = await load('')
    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 401 }))
    await api.authFetch('/api/chat')
    expect(api.tokenProblem.value).toBe('missing')
  })
})
