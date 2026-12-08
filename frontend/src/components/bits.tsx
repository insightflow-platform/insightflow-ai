// Shared building blocks for the v2 pages: async states, stat tiles, badges, actions, polling, downloads.
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link2Off } from 'lucide-react'
import { ApiError } from '../api'
import { useI18n } from '../context'
import { cn } from '../lib/cn'
import type { ApiState } from '../hooks'
import { Badge, type Tone } from './ui/badge'
import { EmptyState } from './ui/empty-state'
import { Skeleton } from './ui/skeleton'
import { useToast } from './ui/toast'
import { ErrorBanner, useFriendly } from './legacy'
import { CountText } from './fx/CountText'

export const SEV_TONE: Record<string, Tone> = { critical: 'red', high: 'amber', medium: 'blue', low: 'slate' }
export const SevBadge = ({ sev }: { sev: string }) => {
  const { td } = useI18n()
  return <Badge tone={SEV_TONE[sev] ?? 'slate'}>{td('sev', sev)}</Badge>
}
export const SimBadge = ({ className }: { className?: string }) => {
  const { t } = useI18n()
  return <Badge tone="purple" className={className}>{t('flag.simulated')}</Badge>
}
export const InjBadge = () => {
  const { t } = useI18n()
  return <Badge tone="amber">{t('flag.injected')}</Badge>
}

export function Stat({ label, value, sub, tone, className }: { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: 'ok' | 'warn' | 'bad'; className?: string }) {
  return (
    <div className={cn('stat-tile relative overflow-hidden rounded-2xl border border-line/70 bg-card/50 p-4 transition-[border-color,transform,box-shadow] duration-300 hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-[0_12px_30px_-14px_rgb(var(--primary)/0.6)]', className)}>
      <div className="truncate text-[13px] font-medium text-muted">{label}</div>
      <div className={cn('num mt-2 text-[22px] font-semibold leading-tight tracking-[-0.02em]', tone === 'bad' ? 'text-rose-400' : tone === 'warn' ? 'text-amber-400' : tone === 'ok' ? 'text-emerald-400' : 'text-fg')}><CountText value={value} /></div>
      {sub && <div className="mt-1 truncate text-xs text-muted">{sub}</div>}
    </div>
  )
}

export const Callout = ({ tone = 'blue', children, icon }: { tone?: 'blue' | 'purple' | 'amber'; children: ReactNode; icon?: ReactNode }) => (
  <div className={cn('flex items-start gap-2 rounded-lg border px-3 py-2 text-xs leading-relaxed', tone === 'purple' ? 'border-purple/25 bg-purple/[0.07] text-purple-200' : tone === 'amber' ? 'border-warn/25 bg-warn/[0.07] text-amber-200' : 'border-primary/25 bg-primary/[0.07] text-blue-200')}>
    {icon}<div className="min-w-0 flex-1">{children}</div>
  </div>
)

export function SkeletonBlock({ rows = 4, h = 'h-10' }: { rows?: number; h?: string }) {
  return <div className="space-y-2">{Array.from({ length: rows }, (_, i) => <Skeleton key={i} className={h} />)}</div>
}

/** Loading skeleton, friendly error (with retry) or "not available" empty state around a useApi result. */
export function Async<T>({ state, skeleton, children, emptyIf }: {
  state: ApiState<T>
  skeleton?: ReactNode
  children: (d: T) => ReactNode
  emptyIf?: (d: T) => boolean
}) {
  const { t } = useI18n()
  const { data, loading, error, reload } = state
  if (error === 'NOT_AVAILABLE') return <EmptyState icon={<Link2Off className="h-6 w-6" />} title={t('err.notAvailable')} />
  if (error && !data) return <ErrorBanner message={error} onRetry={reload} />
  if (!data) return <>{skeleton ?? <SkeletonBlock />}</>
  if (emptyIf?.(data)) return <EmptyState title={t('common.noData')} />
  return (
    <div className={cn('transition-opacity', loading && 'opacity-60')}>
      {error && <div className="mb-3"><ErrorBanner message={error} onRetry={reload} /></div>}
      {children(data)}
    </div>
  )
}

/** Runs a write call with a busy flag and toasts; 409/403 messages from the API are shown as-is. */
export function useAction() {
  const { toast } = useToast()
  const friendly = useFriendly()
  const { t } = useI18n()
  const [busy, setBusy] = useState<string | null>(null)
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>, ok?: string | ((r: T) => string | undefined)): Promise<T | undefined> => {
    setBusy(key)
    try {
      const r = await fn()
      const msg = typeof ok === 'function' ? ok(r) : ok
      if (msg) toast({ kind: 'success', title: msg })
      return r
    } catch (e) {
      const m = e instanceof ApiError ? friendly(e.message) : t('err.server')
      toast({ kind: 'error', title: e instanceof ApiError && e.status === 409 ? t('err.conflict') : t('err.actionFailed'), description: m })
      return undefined
    } finally {
      setBusy(null)
    }
  }, [toast, friendly, t])
  return { busy, run }
}

/** Calls `fn` every `ms` while the tab is visible. Returns the last result and a tick counter. */
export function usePoll<T>(fn: () => Promise<T>, ms: number, enabled = true) {
  const [data, setData] = useState<T | null>(null)
  const [at, setAt] = useState<Date | null>(null)
  const [error, setError] = useState(false)
  const ref = useRef(fn)
  ref.current = fn
  useEffect(() => {
    if (!enabled) return
    let alive = true
    let timer: number | undefined
    const tick = async () => {
      if (!document.hidden) {
        try { const d = await ref.current(); if (alive) { setData(d); setAt(new Date()); setError(false) } } catch { if (alive) setError(true) }
      }
      if (alive) timer = window.setTimeout(tick, ms)
    }
    void tick()
    return () => { alive = false; window.clearTimeout(timer) }
  }, [ms, enabled])
  return { data, at, error }
}

export function download(name: string, content: string, mime = 'text/csv;charset=utf-8') {
  const url = URL.createObjectURL(new Blob(['﻿' + content], { type: mime }))
  const a = document.createElement('a')
  a.href = url; a.download = name; a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
export const toCsv = (rows: (string | number | null | undefined)[][]) =>
  rows.map((r) => r.map((c) => { const s = c === null || c === undefined ? '' : String(c); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }).join(',')).join('\n')

export const Label = ({ children }: { children: ReactNode }) => <span className="label">{children}</span>

/** Collapsible raw JSON for evidence that has no dedicated layout. */
export const Json = ({ value }: { value: unknown }) => (
  <pre dir="ltr" className="max-h-64 overflow-auto rounded-xl border border-line/70 bg-surface/40 p-3 text-[11px] leading-relaxed text-fg/80">{JSON.stringify(value, null, 2)}</pre>
)

export function Pager({ offset, limit, count, onChange }: { offset: number; limit: number; count: number; onChange: (o: number) => void }) {
  const { t } = useI18n()
  if (offset === 0 && count < limit) return null
  return (
    <div className="mt-3 flex items-center justify-between text-xs text-muted">
      <span className="num">{offset + 1}-{offset + count}</span>
      <div className="flex gap-1">
        <button className="btn-ghost !py-1" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>{t('common.prev')}</button>
        <button className="btn-ghost !py-1" disabled={count < limit} onClick={() => onChange(offset + limit)}>{t('common.next')}</button>
      </div>
    </div>
  )
}

export const ErrorBannerLite = ({ message }: { message: string }) => <ErrorBanner message={message} />
