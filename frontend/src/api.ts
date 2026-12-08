// Fetch layer: base URL, bearer token, timeouts, AbortController cancellation, retry with backoff for GET,
// session-expiry handling and friendly error codes. UI code never sees raw server errors or stack traces.
const BASE = (localStorage.getItem('insightflow.apiBase') || (import.meta.env.VITE_API_URL as string | undefined) || '/api').replace(/\/+$/, '')
const TOKEN_KEY = 'insightflow.token'
const USER_KEY = 'insightflow.user'
export const EXPIRED_KEY = 'insightflow.expired'

export const getToken = (): string | null => localStorage.getItem(TOKEN_KEY)
export const setSession = (token: string, user: unknown) => {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(USER_KEY, JSON.stringify(user))
  sessionStorage.removeItem(EXPIRED_KEY)
}
export const clearSession = () => {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}
export const getStoredUser = <T,>(): T | null => {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? (JSON.parse(raw) as T) : null
  } catch {
    return null
  }
}

/**
 * `message` is either a short human sentence from the API (4xx detail) or one of the codes
 * NETWORK | TIMEOUT | SERVER | FORBIDDEN | NOT_AVAILABLE | RATE_LIMIT | UNAUTHORIZED | INVALID,
 * which the UI translates (see useFriendly).
 */
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
  get notAvailable() { return this.message === 'NOT_AVAILABLE' }
}

type Listener = () => void
let onUnauthorized: Listener = () => {}
export const setUnauthorizedHandler = (fn: Listener) => {
  onUnauthorized = fn
}

export type Query = Record<string, string | number | boolean | null | undefined>

function qs(q?: Query): string {
  if (!q) return ''
  const p = new URLSearchParams()
  Object.entries(q).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') p.set(k, String(v))
  })
  const s = p.toString()
  return s ? `?${s}` : ''
}

// ---- ambient cancellation: useApi sets the signal while it synchronously starts a fetcher ----
let ambientSignal: AbortSignal | undefined
export function runWithSignal<T>(signal: AbortSignal, fn: () => T): T {
  const prev = ambientSignal
  ambientSignal = signal
  try {
    return fn()
  } finally {
    ambientSignal = prev
  }
}

// ---- connectivity status (drives the offline banner) ----
export const API_STATUS_EVENT = 'insightflow:api-status'
let reachable = true
export const isApiReachable = () => reachable
function setReachable(ok: boolean) {
  if (ok === reachable) return
  reachable = ok
  window.dispatchEvent(new CustomEvent(API_STATUS_EVENT, { detail: ok }))
}

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const id = setTimeout(resolve, ms)
    signal?.addEventListener('abort', () => { clearTimeout(id); reject(new DOMException('Aborted', 'AbortError')) }, { once: true })
  })

interface Opts { query?: Query; body?: unknown; form?: FormData; auth?: boolean; signal?: AbortSignal; timeoutMs?: number; retries?: number }

async function attempt<T>(method: string, path: string, o: Opts, external?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (o.body !== undefined) headers['Content-Type'] = 'application/json'
  const token = getToken()
  if (token && o.auth !== false) headers.Authorization = `Bearer ${token}`

  const ctl = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; ctl.abort() }, o.timeoutMs ?? (method === 'GET' ? 20000 : 45000))
  const onAbort = () => ctl.abort()
  if (external?.aborted) ctl.abort()
  external?.addEventListener('abort', onAbort, { once: true })
  let res: Response
  try {
    res = await fetch(`${BASE}${path}${qs(o.query)}`, { method, headers, body: o.form ?? (o.body !== undefined ? JSON.stringify(o.body) : undefined), signal: ctl.signal })
  } catch (e) {
    if ((e as Error).name === 'AbortError' && !timedOut) throw e
    setReachable(false)
    throw new ApiError(0, timedOut ? 'TIMEOUT' : 'NETWORK')
  } finally {
    clearTimeout(timer)
    external?.removeEventListener('abort', onAbort)
  }
  setReachable(true)

  if (res.status === 401 && o.auth !== false) {
    clearSession()
    sessionStorage.setItem(EXPIRED_KEY, '1')
    onUnauthorized()
    throw new ApiError(401, 'UNAUTHORIZED')
  }
  if (!res.ok) {
    let detail: unknown
    try { detail = (await res.json())?.detail } catch { /* non-JSON error body */ }
    if (res.status >= 500) throw new ApiError(res.status, 'SERVER')
    if (res.status === 403) throw new ApiError(403, typeof detail === 'string' && detail.length < 200 ? detail : 'FORBIDDEN')
    if (res.status === 429) throw new ApiError(429, 'RATE_LIMIT')
    if (res.status === 405 || res.status === 501 || (res.status === 404 && (!detail || detail === 'Not Found'))) throw new ApiError(res.status, 'NOT_AVAILABLE')
    const msg = typeof detail === 'string' ? detail : detail && typeof detail === 'object' ? ((detail as Record<string, unknown>).message ?? (detail as Record<string, unknown>).error) : undefined
    if (typeof msg === 'string' && msg.length < 300) throw new ApiError(res.status, msg)
    throw new ApiError(res.status, res.status === 422 ? 'INVALID' : 'SERVER')
  }
  if (res.status === 204) return undefined as T
  try {
    return (await res.json()) as T
  } catch {
    throw new ApiError(res.status, 'SERVER')
  }
}

async function request<T>(method: string, path: string, o: Opts = {}): Promise<T> {
  const external = o.signal ?? ambientSignal // captured synchronously, before the first await
  const max = method === 'GET' ? (o.retries ?? 2) : 0 // writes are never auto-retried
  for (let n = 0; ; n++) {
    try {
      return await attempt<T>(method, path, o, external)
    } catch (e) {
      const retryable = e instanceof ApiError && (e.status === 0 || e.status >= 500)
      if (!retryable || n >= max) throw e
      await sleep(400 * 2 ** n + Math.random() * 250, external)
    }
  }
}

export const api = {
  get: <T,>(path: string, query?: Query, signal?: AbortSignal) => request<T>('GET', path, { query, signal }),
  post: <T,>(path: string, body?: unknown, query?: Query, o?: { signal?: AbortSignal; timeoutMs?: number }) => request<T>('POST', path, { body: body ?? {}, query, ...o }),
  put: <T,>(path: string, body?: unknown) => request<T>('PUT', path, { body: body ?? {} }),
  patch: <T,>(path: string, body?: unknown) => request<T>('PATCH', path, { body: body ?? {} }),
  del: <T,>(path: string) => request<T>('DELETE', path),
  postForm: <T,>(path: string, form: FormData) => request<T>('POST', path, { form, timeoutMs: 120000 }),
  login: <T,>(body: unknown) => request<T>('POST', '/auth/login', { body, auth: false }),
  guest: <T,>() => request<T>('POST', '/auth/guest', { auth: false }),
}

/** Best-effort client error report; failures (including a 404 while the endpoint does not exist yet) are ignored. */
export async function reportClientError(payload: Record<string, unknown>): Promise<void> {
  try {
    const token = getToken()
    if (!token) return
    await fetch(`${BASE}/errors/report`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({ source: 'frontend', ...payload }),
      signal: AbortSignal.timeout(5000),
      keepalive: true,
    })
  } catch {
    /* never throw from reporting */
  }
}
