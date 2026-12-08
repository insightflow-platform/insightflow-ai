import { api, ApiError } from '../api'
import type { DemoCtx, Flag, Msg, StepResult } from './types'

export const now = () => new Date().toLocaleTimeString('en-GB', { hour12: false })
export const addDays = (iso: string, n: number) => {
  const d = new Date(`${iso}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}
/** Data "today": the dataset ends on 2011-12-09. */
export const DATA_END = '2011-12-09'

export type Call<T> = { ok: true; data: T } | { ok: false; unavailable: boolean; code: string }

/** One API call that never throws; maps "endpoint missing" to unavailable. Writes are not retried by the api layer. */
export async function call<T = Record<string, unknown>>(ctx: DemoCtx, method: 'GET' | 'POST', path: string, body?: unknown, query?: Record<string, string | number | undefined>): Promise<Call<T>> {
  try {
    const data = method === 'GET' ? await api.get<T>(path, query, ctx.signal) : await api.post<T>(path, body, query, { signal: ctx.signal })
    return { ok: true, data }
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    if (e instanceof ApiError) return { ok: false, unavailable: e.notAvailable, code: e.message }
    return { ok: false, unavailable: false, code: 'SERVER' }
  }
}

export const unavailable = (endpoints: string[], summary?: Msg): StepResult => ({
  status: 'unavailable', endpoints,
  summary: summary ?? { en: 'Endpoint not available yet', ar: 'نقطة النهاية غير متاحة بعد' },
})
export const failed = (code: string, endpoints: string[]): StepResult => ({
  status: 'failed', errorCode: code, endpoints,
  summary: { en: 'The step could not complete', ar: 'تعذر إكمال الخطوة' },
})
/** Turns a failed call into the matching StepResult. */
export const fromFail = (c: Extract<Call<unknown>, { ok: false }>, endpoints: string[]): StepResult => (c.unavailable ? unavailable(endpoints) : failed(c.code, endpoints))

const scalar = (v: unknown): v is string | number | boolean => ['string', 'number', 'boolean'].includes(typeof v)
const fmt = (v: unknown) => (typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : String(v))

/** Generic, defensive rendering of an unknown JSON object: top-level scalars as key/values, first array of objects as a table. */
export function describe(data: unknown, max = 8): Pick<StepResult, 'kv' | 'table'> {
  const out: Pick<StepResult, 'kv' | 'table'> = {}
  if (!data || typeof data !== 'object') return out
  const obj = data as Record<string, unknown>
  const kv = Object.entries(obj).filter(([, v]) => scalar(v)).slice(0, max).map(([k, v]) => ({ k, v: fmt(v) }))
  if (kv.length) out.kv = kv
  const arr = Array.isArray(data) ? data : Object.values(obj).find((v) => Array.isArray(v) && v.length > 0 && typeof v[0] === 'object')
  if (Array.isArray(arr) && arr.length && typeof arr[0] === 'object' && arr[0]) {
    const cols = Object.keys(arr[0] as object).filter((k) => scalar((arr[0] as Record<string, unknown>)[k])).slice(0, 6)
    if (cols.length) out.table = { columns: cols, rows: arr.slice(0, 8).map((r) => cols.map((c) => { const v = (r as Record<string, unknown>)[c]; return scalar(v) ? fmt(v) : '' })) }
  }
  return out
}

export const okResult = (summary: Msg, data: unknown, extra: Partial<StepResult> = {}, flags?: Flag[]): StepResult => ({ status: 'ok', summary, ...describe(data), ...(flags ? { flags } : {}), ...extra })

// Workflow names come from the live catalogue (GET /automation/overview) so the demo never shows a name the API does not list.
let catalogue: Promise<Record<string, string>> | null = null
export const loadCatalogue = (): Promise<Record<string, string>> => {
  catalogue ??= api.get<{ workflows: { id: string; name: string }[] }>('/automation/overview')
    .then((r) => Object.fromEntries(r.workflows.map((w) => [w.id, w.name.replace(/^WF-\d+\s*/, '')])))
    .catch(() => { catalogue = null; return {} })
  return catalogue
}
