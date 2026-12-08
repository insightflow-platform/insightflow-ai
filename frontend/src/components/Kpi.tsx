import { useEffect, useRef, useState, type RefObject } from 'react'
import { useRevealed } from './fx/reveal'

const NO_REF = { current: null }
import { useReducedMotion } from 'framer-motion'
import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react'
import { useI18n } from '../context'
import { changeColor, gbp, num, pct, plainPct } from '../format'
import { Badge } from './legacy'

export function formatValue(unit: string, v: number): string {
  if (unit === 'GBP') return gbp(v)
  if (unit === 'pct') return plainPct(v, 2)
  return num(v)
}

export function Delta({ value, invert, pill }: { value: number | null | undefined; invert?: boolean; pill?: boolean }) {
  const { t } = useI18n()
  if (value === null || value === undefined) return <span className="text-xs text-muted">{t('common.na')}</span>
  const Icon = value > 0 ? ArrowUpRight : value < 0 ? ArrowDownRight : Minus
  const good = invert ? value < 0 : value > 0
  const tint = value === 0 ? 'bg-surface/70' : good ? 'bg-ok/10' : 'bg-crit/10'
  return (
    <span className={`num inline-flex items-center gap-0.5 text-xs font-semibold ${changeColor(value, invert)} ${pill ? `rounded-full px-1.5 py-0.5 ${tint}` : ''}`}>
      <Icon className="h-3.5 w-3.5 rtl:-scale-x-100" />
      {pct(value)}
    </span>
  )
}

/** Counts from 0 to `to` with an ease-out, restarting when the value changes (new period). */
export function useCountUp(to: number, ms = 1200, delay = 0, ref?: RefObject<Element | null>) {
  const reduce = useReducedMotion()
  const [v, setV] = useState(reduce ? to : 0)
  // With a ref, the count waits until the figure is actually on screen.
  const seen = useRevealed(ref ?? NO_REF, 0.5)
  const go = !ref || seen
  useEffect(() => {
    if (reduce) { setV(to); return }
    if (!go) return
    let raf = 0
    const t0 = performance.now() + delay
    const step = (now: number) => {
      const k = Math.min(1, Math.max(0, (now - t0) / ms))
      setV(to * (1 - Math.pow(1 - k, 4)))
      if (k < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [to, ms, delay, reduce, go])
  return v
}

// One plain sentence per KPI, so a first-time viewer knows what they are looking at.
const HINT: Record<string, { en: string; ar: string }> = {
  revenue: { en: 'Money from product sales in this period', ar: 'المبيعات من المنتجات في هذه الفترة' },
  net_revenue: { en: 'Revenue after returns and cancellations', ar: 'الإيرادات بعد المرتجعات والإلغاءات' },
  est_profit: { en: 'Revenue minus estimated product cost', ar: 'الإيرادات ناقص التكلفة التقديرية' },
  orders: { en: 'Invoices placed', ar: 'عدد الفواتير' },
  customers: { en: 'Customers who bought at least once', ar: 'عملاء اشتروا مرة واحدة على الأقل' },
  new_customers: { en: 'First purchase in this period', ar: 'أول شراء لهم في هذه الفترة' },
  avg_order_value: { en: 'Revenue divided by orders', ar: 'الإيرادات مقسومة على الطلبات' },
  cancellation_rate_pct: { en: 'Share of orders cancelled; lower is better', ar: 'نسبة الطلبات الملغاة، الأقل أفضل' },
}

/** Glass KPI tile: quiet label, large tabular figure, change as a tinted pill. */
export function KpiCard({ label, unit, value, change, estimated, invert, previousLabel, index = 0, hintKey }: {
  label: string
  unit: string
  value: number
  change: number | null
  estimated?: boolean
  invert?: boolean
  previousLabel: string
  index?: number
  hintKey?: string
}) {
  const { t, lang } = useI18n()
  const box = useRef<HTMLDivElement>(null)
  const shown = useCountUp(value, 1300, 120 + index * 70, box)
  const hint = hintKey ? HINT[hintKey]?.[lang as 'en' | 'ar'] : undefined
  return (
    <div ref={box} className="glass group relative flex min-h-[132px] flex-col overflow-hidden p-4 transition-[border-color,transform] duration-300 hover:-translate-y-0.5 hover:border-primary/40 sm:p-5"
      style={{ animation: 'fadeUp .7s cubic-bezier(.16,1,.3,1) both', animationDelay: `${index * 70}ms` }}>
      <span className="pointer-events-none absolute -end-10 -top-10 h-28 w-28 rounded-full bg-primary/10 blur-2xl transition-opacity duration-500 group-hover:bg-primary/20" aria-hidden />
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[13px] font-medium text-muted">{label}</span>
        {estimated && <Badge tone="amber" className="!py-0">{t('common.estimated')}</Badge>}
      </div>
      <div className="num mt-auto truncate pt-3 text-[22px] font-semibold leading-none tracking-[-0.03em] text-fg sm:text-[28px]">{formatValue(unit, shown)}</div>
      {hint && <div className="mt-1.5 truncate text-[11.5px] text-muted/90" title={hint}>{hint}</div>}
      <div className="mt-3 flex items-center gap-2">
        <Delta value={change} invert={invert} pill />
        <span className="truncate text-xs text-muted">{previousLabel}</span>
      </div>
    </div>
  )
}
