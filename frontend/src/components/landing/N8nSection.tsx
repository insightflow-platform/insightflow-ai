import { useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { ArrowUpRight } from 'lucide-react'
import { useI18n } from '../../context'
import { WF_CATEGORY_LABEL, WF_DOCS, type WfCategory, type WfDoc } from '../../data/workflowDocs'
import { cn } from '../../lib/cn'
import { BrandTile, EASE, useMedia } from './shared'

const CATS: WfCategory[] = ['agents', 'monitoring', 'ml', 'decisions', 'operations']
const mainSteps = (w: WfDoc) => w.steps.filter((s) => s.title.en !== 'If something fails')

/** The workflow as a live circuit: trigger on the left, one node per step on a wave, a pulse running the whole chain. */
function Circuit({ n, id }: { n: number; id: string }) {
  const reduce = useReducedMotion()
  const W = 560
  const pts = Array.from({ length: n + 1 }, (_, i) => [28 + (i * (W - 56)) / n, 58 + (i % 2 ? -22 : 22) * (i === 0 ? 0 : 1)] as const)
  const d = pts.reduce((acc, [x, y], i) => {
    if (i === 0) return `M${x},${y}`
    const [px, py] = pts[i - 1]
    const mx = (px + x) / 2
    return `${acc} C${mx},${py} ${mx},${y} ${x},${y}`
  }, '')
  const DUR = 3.6
  return (
    <svg viewBox={`0 0 ${W} 116`} className="mt-5 w-full overflow-visible" aria-hidden>
      <defs>
        <linearGradient id={`wf-g-${id}`} x1="0" x2="1">
          <stop offset="0" stopColor="rgb(var(--cyan))" />
          <stop offset="0.5" stopColor="rgb(var(--primary))" />
          <stop offset="1" stopColor="rgb(var(--purple))" />
        </linearGradient>
        <filter id={`wf-glow-${id}`} x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3" /></filter>
      </defs>
      <path d={d} fill="none" className="stroke-line" strokeWidth="6" strokeLinecap="round" />
      <motion.path d={d} fill="none" stroke={`url(#wf-g-${id})`} strokeWidth="2.2" strokeLinecap="round"
        initial={reduce ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.9, ease: EASE }} />
      {!reduce && (
        <g>
          <circle r="7" fill="rgb(var(--cyan))" opacity="0.5" filter={`url(#wf-glow-${id})`}><animateMotion dur={`${DUR}s`} repeatCount="indefinite" path={d} /></circle>
          <circle r="3" fill="#fff"><animateMotion dur={`${DUR}s`} repeatCount="indefinite" path={d} /></circle>
        </g>
      )}
      {pts.map(([x, y], i) => (
        <g key={i}>
          {!reduce && <circle cx={x} cy={y} r="13" fill="none" stroke={`url(#wf-g-${id})`} strokeWidth="1.5" className="lp-node-ping" style={{ animationDelay: `${(i / n) * DUR}s` }} />}
          {i === 0
            ? <rect x={x - 11} y={y - 11} width="22" height="22" rx="6" transform={`rotate(45 ${x} ${y})`} fill={`url(#wf-g-${id})`} />
            : <circle cx={x} cy={y} r="11" className="fill-card" stroke={`url(#wf-g-${id})`} strokeWidth="1.8" />}
          <text x={x} y={y + 3.6} textAnchor="middle" className={i === 0 ? 'fill-white font-mono text-[10px] font-semibold' : 'fill-fg font-mono text-[10px] font-medium'}
            style={i === 0 ? { fill: '#fff' } : undefined}>{i === 0 ? '▶' : i}</text>
        </g>
      ))}
    </svg>
  )
}

function Detail({ w }: { w: WfDoc }) {
  const { t, lang } = useI18n()
  const reduce = useReducedMotion()
  const steps = mainSteps(w)
  return (
    <motion.div key={w.id} initial={reduce ? false : { opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6, transition: { duration: 0.15 } }}
      transition={{ duration: 0.35, ease: EASE }}>
      <div className="flex items-center gap-3">
        <BrandTile slug="n8n" size="36px" />
        <span className="font-mono text-[13px] text-muted" dir="ltr">{w.id}</span>
        <span className="text-[13px] text-muted">{WF_CATEGORY_LABEL[w.category][lang]}</span>
      </div>
      <h3 className="mt-4 text-[clamp(24px,2.4vw,32px)] font-semibold leading-tight tracking-[-0.03em] text-fg">{w.title[lang]}</h3>
      <p className="mt-2.5 text-[16px] leading-relaxed text-muted">{w.summary[lang]}</p>
      <Circuit n={steps.length} id={w.id} />
      <div className="mt-4 rounded-xl border border-line/70 bg-bg/40 px-4 py-3">
        <div className="text-[13px] font-medium text-fg">{t('l4.n8n.trigger')}</div>
        <p className="mt-0.5 text-[14px] leading-relaxed text-muted">{w.trigger[lang]}</p>
      </div>
      <div className="mt-6 text-[13px] font-medium text-fg">{t('l4.n8n.steps')}</div>
      <ol className="relative mt-3">
        {steps.map((s, i) => (
          <motion.li key={i} initial={reduce ? false : { opacity: 0, x: lang === 'ar' ? -8 : 8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.05 + i * 0.045, duration: 0.35, ease: EASE }}
            className="relative flex gap-3.5 py-1.5">
            <span className="num relative z-[1] grid h-[31px] w-[31px] shrink-0 place-items-center rounded-[10px] border border-line bg-card text-[12px] font-medium text-fg shadow-card">{i + 1}</span>
            <div className="min-w-0 pt-1">
              <div className="text-[15px] font-medium text-fg">{s.title[lang]}</div>
              <div className="mt-0.5 line-clamp-2 text-[13.5px] leading-snug text-muted">{s.detail[lang]}</div>
            </div>
          </motion.li>
        ))}
      </ol>
      <Link to={`/workflows/${w.id}`} className="btn-primary mt-6 h-11 px-5">{t('l4.n8n.open')}<ArrowUpRight className="h-4 w-4 rtl:-scale-x-100" /></Link>
    </motion.div>
  )
}

export default function N8nSection() {
  const { t, lang } = useI18n()
  const desktop = useMedia('(min-width: 1024px)', true)
  const [sel, setSel] = useState('WF-04')
  const w = WF_DOCS.find((d) => d.id === sel) ?? WF_DOCS[0]
  return (
    <section id="automations" className="mx-auto max-w-[1240px] scroll-mt-16 px-5 py-24 sm:py-32">
      <div className="grid items-end gap-6 lg:grid-cols-[minmax(0,1fr)_auto]">
        <div>
          <div className="mb-6"><BrandTile slug="n8n" size="56px" /></div>
          <h2 className="max-w-[18ch] text-balance text-[clamp(34px,4.6vw,64px)] font-semibold leading-[1.04] tracking-[-0.04em] text-fg">{t('l4.n8n.title')}</h2>
          <p className="mt-4 max-w-[40rem] text-[17px] leading-relaxed text-muted">{t('l4.n8n.sub')}</p>
        </div>
      </div>

      <div className="mt-14 grid gap-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-12">
        <div className="space-y-8">
          {CATS.map((c) => (
            <div key={c}>
              <h3 className="mb-2 text-[14px] font-medium text-muted">{WF_CATEGORY_LABEL[c][lang]}</h3>
              <ul className="divide-y divide-line/60 border-y border-line/60">
                {WF_DOCS.filter((d) => d.category === c).map((d) => {
                  const on = desktop && d.id === sel
                  return (
                    <li key={d.id}>
                      <Link
                        to={`/workflows/${d.id}`}
                        onMouseEnter={() => desktop && setSel(d.id)}
                        onFocus={() => desktop && setSel(d.id)}
                        className={cn('group relative flex items-baseline gap-4 rounded-xl px-3 py-3 outline-offset-0 transition-colors duration-200',
                          on ? 'bg-card/80 shadow-card' : 'hover:bg-card/50')}
                      >
                        <span className={cn('num w-[44px] shrink-0 font-mono text-[12.5px]', on ? 'text-primary' : 'text-muted')}>{d.id}</span>
                        <span className="min-w-0 flex-1">
                          <span className="block text-[16px] font-medium tracking-[-0.01em] text-fg">{d.title[lang]}</span>
                          {!desktop && <span className="mt-1 block text-[14px] leading-snug text-muted">{d.summary[lang]}</span>}
                        </span>
                        <ArrowUpRight className={cn('h-4 w-4 shrink-0 self-center text-muted transition-[opacity,transform] duration-200 rtl:-scale-x-100',
                          on ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100')} aria-hidden />
                      </Link>
                    </li>
                  )
                })}
              </ul>
            </div>
          ))}
        </div>
        {desktop && (
          <div>
            <div className="glass-strong sticky top-24 p-7" aria-live="polite">
              <AnimatePresence mode="wait" initial={false}><Detail key={w.id} w={w} /></AnimatePresence>
            </div>
          </div>
        )}
      </div>
    </section>
  )
}
