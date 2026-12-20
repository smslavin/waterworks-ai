// Attaches the shared-secret token to requests that hit gated backend routes.
// A no-op in the default loopback-bound deployment, where the backend doesn't
// check it. See chat-ui/auth.py.
//
// backend.py's index() embeds the token in <meta name="api-token"> only for a
// request that presented it (?token=), so a reload of the bare URL gets an
// empty tag. The page keeps the token it was given in localStorage and takes
// it out of the address bar, like the mobile page (docs/MOBILE.md), under the
// same key: both pages share this origin (gh-109).
import { ref } from 'vue'

const TOKEN_KEY = 'waterworks.apiToken'

// Set by authFetch on a 401: no token was sent, or the one sent was refused.
// TokenPrompt shows a form for either.
export const tokenProblem = ref<'missing' | 'refused' | null>(null)

let memoryToken = storedToken()

function storedToken(): string {
  try { return localStorage.getItem(TOKEN_KEY) ?? '' } catch { return '' }
}

export function saveToken(value: string): void {
  memoryToken = value
  try { localStorage.setItem(TOKEN_KEY, value) } catch { /* private mode: this page only */ }
}

function embeddedToken(): string {
  return document.querySelector('meta[name="api-token"]')?.getAttribute('content') ?? ''
}

// On load: the server only embeds a token that is valid (or, on loopback, its
// own), so it replaces whatever was stored. Then drop ?token= from the URL.
;(function takeTokenFromPage() {
  const embedded = embeddedToken()
  if (embedded && embedded !== memoryToken) saveToken(embedded)
  const url = new URL(location.href)
  if (!url.searchParams.has('token')) return
  url.searchParams.delete('token')
  history.replaceState(history.state, '', url.pathname + url.search + url.hash)
})()

export function apiToken(): string {
  return embeddedToken() || memoryToken
}

export async function authFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const token = apiToken()
  let resp: Response
  if (!token) {
    resp = await fetch(input, init)
  } else {
    const headers = new Headers(init.headers)
    headers.set('Authorization', `Bearer ${token}`)
    resp = await fetch(input, { ...init, headers })
  }
  if (resp.status === 401) tokenProblem.value = token ? 'refused' : 'missing'
  return resp
}
