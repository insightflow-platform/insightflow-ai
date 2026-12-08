import { useEffect, useRef, useState } from 'react'
import { useReducedMotion } from 'framer-motion'
import { Lock, RotateCcw, ScrollText, ShieldCheck } from 'lucide-react'
import { useI18n } from '../../context'
import { ar, en } from '../../i18n'
import REVENUE from '../../data/landingRevenue.json'
import { cn } from '../../lib/cn'
import { clamp01, useActive, useRafLoop } from './shared'

const SQL = [
  'SELECT SUM(line_amount) AS revenue',
  'FROM core.invoice_lines',
  "WHERE line_type = 'product'",
  "  AND invoice_type = 'sale'",
  "  AND invoice_date >= '2011-11-01'",
  "  AND invoice_date <  '2011-12-01';",
]
const ANSWER = REVENUE.find((m) => m.month === '2011-11')!.revenue
const END = 4200

/** Timeline in ms: questions type (0-1100), links draw (1100-1600), SQL (1600-2700), answer (2700-3500). */
function useClock(ref: React.RefObject<HTMLElement>) {
  const reduce = useReducedMotion()
  const visible = useActive(ref, '-15% 0px')
  const [t, setT] = useState(reduce ? END : 0)
  const [run, setRun] = useState(0)
  useRafLoop(!reduce && visible && t < END, (_now, dt) => setT((v) => Math.min(END, v + dt)))
  useEffect(() => { if (run) setT(0) }, [run])
  return { t: reduce ? END : t, replay: () => setRun((r) => r + 1), done: t >= END }
}

function Typed({ text, k, dir, className }: { text: string; k: number; dir: 'ltr' | 'rtl'; className?: string }) {
  const n = Math.round(text.length * clamp01(k))
  return (
    <p dir={dir} className={cn('relative', className)}>
      <span className="invisible">{text}</span>
      <span className={cn('absolute inset-0', k > 0 && k < 1 && 'lp-caret')}>{text.slice(0, n)}</span>
    </p>
  )
}

function Link2({ k, vertical }: { k: number; vertical?: boolean }) {
  return vertical ? (
    <svg viewBox="0 0 20 40" className="mx-auto h-10 w-5" aria-hidden>
      <path d="M10 0V40" className="stroke-line" strokeWidth="2" fill="none" />
      <path d="M10 0V40" className="stroke-primary" strokeWidth="2" fill="none" pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - k} />
    </svg>
  ) : (
    <svg viewBox="0 0 64 200" preserveAspectRatio="none" className="h-[200px] w-full" aria-hidden>
      {['M0 50 C32 50 32 100 64 100', 'M0 150 C32 150 32 100 64 100', 'M0 100 H64'].map((d, i) => (
        <g key={i} className={i === 2 ? 'hidden' : ''}>
          <path d={d} className="stroke-line" strokeWidth="2" fill="none" vectorEffect="non-scaling-stroke" />
          <path d={d} className="stroke-primary" strokeWidth="2" fill="none" vectorEffect="non-scaling-stroke" pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - k} />
        </g>
      ))}
    </svg>
  )
}

export default function AskSection() {
  const { t, lang } = useI18n()
  const ref = useRef<HTMLDivElement>(null)
  const { t: ms, replay, done } = useClock(ref)
  const q = clamp01(ms / 1100)
  const link = clamp01((ms - 1100) / 500)
  const sqlLines = Math.floor(clamp01((ms - 1600) / 1100) * SQL.length + 0.001)
  const guard = ms > 2600
  const link2 = clamp01((ms - 2600) / 400)
  const ans = clamp01((ms - 2800) / 800)
  const eased = 1 - Math.pow(1 - ans, 3)
  const shown = Math.round(ANSWER * eased)
  const fmt = new Intl.NumberFormat('en-GB')
  return (
    <section id="ask" className="mx-auto max-w-[1240px] scroll-mt-16 px-5 py-24 sm:py-32">
      <h2 className="max-w-[18ch] text-balance text-[clamp(34px,4.6vw,64px)] font-semibold leading-[1.04] tracking-[-0.04em] text-fg">{t('l4.ask.title')}</h2>
      <p className="mt-4 max-w-[36rem] text-[17px] leading-relaxed text-muted">{t('l4.ask.sub')}</p>

      <div ref={ref} dir="ltr" className="mt-14 grid items-center gap-3 lg:grid-cols-[minmax(0,1fr)_64px_minmax(0,1.3fr)_64px_minmax(0,0.85fr)] lg:gap-0">
        <div className="space-y-6 lg:space-y-[56px]">
          <div className="glass w-full rounded-[22px] rounded-ee-md p-4">
            <div className="mb-1 text-[12px] text-muted">English</div>
            <Typed text={en['suggest.1']} k={q} dir="ltr" className="text-[16px] font-medium leading-snug text-fg" />
          </div>
          <div className="glass w-full rounded-[22px] rounded-es-md p-4 text-right">
            <div className="mb-1 text-[12px] text-muted" dir="rtl">العربية</div>
            <Typed text={ar['suggest.1']} k={q} dir="rtl" className="text-[17px] font-medium leading-snug text-fg" />
          </div>
        </div>
        <div className="lg:hidden"><Link2 k={link} vertical /></div>
        <div className="hidden lg:block"><Link2 k={link} /></div>

        <div className="glass-strong overflow-hidden p-0">
          <div className={cn('flex items-center gap-2 border-b border-line/70 px-4 py-2.5 text-[13px] transition-colors duration-300', guard ? 'text-ok' : 'text-muted')}>
            <ShieldCheck className="h-4 w-4" />
            <span>{guard ? t('l4.ask.guard') : t('l4.ask.checking')}</span>
          </div>
          <pre className="min-h-[150px] overflow-x-auto px-4 py-3.5 font-mono text-[12.5px] leading-[1.75] text-fg">
            {SQL.map((l, i) => (
              <div key={i} className="transition-[opacity,transform] duration-300" style={{ opacity: i < sqlLines ? 1 : 0, transform: i < sqlLines ? 'none' : 'translateY(4px)' }}>{l}</div>
            ))}
          </pre>
        </div>
        <div className="lg:hidden"><Link2 k={link2} vertical /></div>
        <div className="hidden lg:block"><svg viewBox="0 0 64 20" preserveAspectRatio="none" className="h-5 w-full" aria-hidden><path d="M0 10H64" className="stroke-line" strokeWidth="2" vectorEffect="non-scaling-stroke" /><path d="M0 10H64" className="stroke-primary" strokeWidth="2" vectorEffect="non-scaling-stroke" pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - link2} /></svg></div>

        <div className="glass p-6" dir={lang === 'ar' ? 'rtl' : 'ltr'} style={{ opacity: 0.35 + 0.65 * ans }}>
          <div className="num text-[clamp(30px,3vw,40px)] font-semibold leading-none tracking-[-0.03em] text-fg">{ans > 0 ? `£${fmt.format(shown)}` : '£ ...'}</div>
          <div className="mt-2 text-[14px] text-muted">{t('l4.ask.answer')}</div>
        </div>
      </div>

      <div className="mt-10 flex flex-wrap items-center gap-x-8 gap-y-3 text-[15px] text-fg">
        <span className="flex items-center gap-2"><Lock className="h-4 w-4 text-primary" />{t('l4.ask.ro')}</span>
        <span className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-primary" />{t('l4.ask.blocked')}</span>
        <span className="flex items-center gap-2"><ScrollText className="h-4 w-4 text-primary" />{t('l4.ask.audited')}</span>
        <button type="button" onClick={replay} disabled={!done} className="btn-ghost ms-auto h-11 px-4 text-[14px]"><RotateCcw className="h-3.5 w-3.5" />{t('l4.ask.replay')}</button>
      </div>
      <p className="mt-4 max-w-[44rem] text-[13px] leading-relaxed text-muted">{t('l4.ask.note')}</p>
    </section>
  )
}
