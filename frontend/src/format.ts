const nf0 = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 })
const nf2 = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 })

export const num = (v: number | null | undefined, digits = 0): string =>
  v === null || v === undefined || Number.isNaN(v) ? '-' : digits === 0 ? nf0.format(v) : nf2.format(Number(v.toFixed(digits)))

export const gbp = (v: number | null | undefined, digits = 0): string => {
  if (v === null || v === undefined || Number.isNaN(v)) return '-'
  const s = (digits === 0 ? nf0 : new Intl.NumberFormat('en-GB', { minimumFractionDigits: digits, maximumFractionDigits: digits })).format(Math.abs(v))
  return `${v < 0 ? '-' : ''}£${s}`
}

export const gbpCompact = (v: number): string => {
  const a = Math.abs(v)
  if (a >= 1e6) return `£${(v / 1e6).toFixed(1)}M`
  if (a >= 1e3) return `£${(v / 1e3).toFixed(a >= 1e5 ? 0 : 1)}k`
  return `£${v.toFixed(0)}`
}

export const compact = (v: number): string => {
  const a = Math.abs(v)
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`
  if (a >= 1e3) return `${(v / 1e3).toFixed(a >= 1e5 ? 0 : 1)}k`
  return v.toFixed(0)
}

export const pct = (v: number | null | undefined, digits = 1): string =>
  v === null || v === undefined || Number.isNaN(v) ? 'n/a' : `${v > 0 ? '+' : ''}${v.toFixed(digits)}%`

export const plainPct = (v: number | null | undefined, digits = 1): string =>
  v === null || v === undefined || Number.isNaN(v) ? '-' : `${v.toFixed(digits)}%`

export const ratioPct = (v: number | null | undefined, digits = 0): string =>
  v === null || v === undefined ? '-' : `${(v * 100).toFixed(digits)}%`

// Left-to-right isolate so Latin dates stay intact inside Arabic sentences.
const isolate = (s: string): string => `⁦${s}⁩`

export const dateShort = (iso: string | null | undefined): string => {
  if (!iso) return '-'
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso)
  if (Number.isNaN(d.getTime())) return iso
  return isolate(d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }))
}

export const dateTime = (iso: string | null | undefined): string => {
  if (!iso) return '-'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return isolate(d.toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }))
}

export const monthLabel = (iso: string): string => {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`)
  return d.toLocaleDateString('en-GB', { month: 'short', year: '2-digit' })
}

export const shortDay = (iso: string): string => {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
}

/** Colour class for a signed change (green positive, red negative). `invert` for metrics where lower is better. */
export const changeColor = (v: number | null | undefined, invert = false): string => {
  if (v === null || v === undefined || v === 0) return 'text-slate-400'
  const good = invert ? v < 0 : v > 0
  return good ? 'text-emerald-400' : 'text-rose-400'
}

export const newSessionId = (): string => `web-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`
