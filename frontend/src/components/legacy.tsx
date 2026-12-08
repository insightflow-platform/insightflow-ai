// v1 helper components kept API-compatible so existing pages keep working; styled with the v2 tokens.
import { useEffect, useState, type ReactNode } from 'react'
import { AlertTriangle, Check, ChevronRight, Copy, Loader2, RefreshCw, X } from 'lucide-react'
import { useI18n } from '../context'
import { cn } from '../lib/cn'
import { Badge, type Tone } from './ui/badge'
import { Card } from './ui/card'
import { EmptyState } from './ui/empty-state'
import { Skeleton } from './ui/skeleton'
import { Table } from './ui/table'
import { PageHero } from './fx/PageHero'

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(' ')
export { Card, Badge, Skeleton, Table }
export type { Tone }

/** Page hero: a glass band with the page's own living visual behind it, a live clock, and the title rising in word by word. */
export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return <PageHero title={title} subtitle={subtitle} actions={actions} />
}

export function CardSkeleton({ height = 'h-64' }: { height?: string }) {
  return (
    <div className="glass p-5">
      <Skeleton className="mb-4 h-4 w-1/3" />
      <Skeleton className={cx('w-full', height)} />
    </div>
  )
}

/** Maps the api layer's message codes to friendly, translated text. Never shows raw errors. */
export function useFriendly() {
  const { t } = useI18n()
  return (message: string): string => {
    switch (message) {
      case 'NETWORK': return t('err.network')
      case 'TIMEOUT': return t('err.timeout')
      case 'SERVER': return t('err.server')
      case 'FORBIDDEN': return t('err.forbidden')
      case 'NOT_AVAILABLE': return t('err.notAvailable')
      case 'RATE_LIMIT': return t('err.rateLimit')
      case 'UNAUTHORIZED': return t('err.session')
      default: return message
    }
  }
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const { t } = useI18n()
  const friendly = useFriendly()
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-crit/30 bg-crit/10 px-4 py-3 text-sm text-rose-300">
      <AlertTriangle className="h-4 w-4 shrink-0" />
      <span className="min-w-0 flex-1 break-words">{friendly(message)}</span>
      {onRetry && (
        <button onClick={onRetry} className="btn-ghost !py-1.5">
          <RefreshCw className="h-3.5 w-3.5" /> {t('common.retry')}
        </button>
      )}
    </div>
  )
}

export function Empty({ title, hint, icon }: { title: string; hint?: string; icon?: ReactNode }) {
  return <EmptyState title={title} hint={hint} icon={icon} />
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn('h-4 w-4 animate-spin', className)} />
}

export function CopyButton({ text }: { text: string }) {
  const { t } = useI18n()
  const [done, setDone] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setDone(true)
      setTimeout(() => setDone(false), 1500)
    } catch {
      /* clipboard unavailable */
    }
  }
  return (
    <button onClick={copy} className="btn-ghost !px-2 !py-1 text-xs" aria-label={t('common.copy')}>
      {done ? <Check className="h-3.5 w-3.5 text-ok" /> : <Copy className="h-3.5 w-3.5" />}
      {done ? t('common.copied') : t('common.copy')}
    </button>
  )
}

export function Drawer({ open, onClose, title, children, width = 'max-w-xl' }: {
  open: boolean
  onClose: () => void
  title: ReactNode
  children: ReactNode
  width?: string
}) {
  const { t } = useI18n()
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = ''
    }
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-bg/60 backdrop-blur-sm" onClick={onClose} />
      <aside className={cx('relative flex h-full w-full flex-col border-s border-line/70 bg-side/85 backdrop-blur-2xl shadow-float', width)}>
        <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-4">
          <h2 className="min-w-0 truncate text-base font-semibold text-fg">{title}</h2>
          <button onClick={onClose} className="btn-ghost !p-1.5" aria-label={t('common.close')}>
            <X className="h-4 w-4" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto p-5">{children}</div>
      </aside>
    </div>
  )
}

/** Segmented control (v1 API). */
export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: { id: T; label: string; icon?: ReactNode }[] }) {
  return (
    <div className="inline-flex rounded-full bg-surface/80 p-1" role="tablist">
      {items.map((i) => (
        <button
          key={i.id}
          role="tab"
          aria-selected={value === i.id}
          onClick={() => onChange(i.id)}
          className={cx(
            'inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors',
            value === i.id ? 'bg-card text-fg shadow-sm' : 'text-muted hover:text-fg',
          )}
        >
          {i.icon}
          {i.label}
        </button>
      ))}
    </div>
  )
}

export function Collapsible({ title, icon, right, defaultOpen = false, preview, children }: {
  title: string
  /** Shown under the header while collapsed. */
  preview?: ReactNode
  icon?: ReactNode
  right?: ReactNode
  defaultOpen?: boolean
  children: ReactNode
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div className="overflow-hidden rounded-xl border border-line/70 bg-card/40">
      <div className="flex items-center justify-between gap-2 px-3 py-2">
        <button onClick={() => setOpen(!open)} className="flex flex-1 items-center gap-2 text-start text-sm font-medium text-fg" aria-expanded={open}>
          <ChevronRight aria-hidden className={cx('h-4 w-4 shrink-0 text-muted transition-transform rtl:rotate-180', open && '!rotate-90')} />
          {icon}
          {title}
        </button>
        {right}
      </div>
      {!open && preview && <div className="px-3 pb-2.5">{preview}</div>}
      {open && <div className="border-t border-line p-3">{children}</div>}
    </div>
  )
}

/** Native select with label (v1 API). */
export function Select({ label, value, onChange, children, className }: {
  label?: string
  value: string
  onChange: (v: string) => void
  children: ReactNode
  className?: string
}) {
  return (
    <label className={className}>
      {label && <span className="label">{label}</span>}
      <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
        {children}
      </select>
    </label>
  )
}
