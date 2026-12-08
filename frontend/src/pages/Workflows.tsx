import { useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion, useReducedMotion, useScroll, useTransform } from 'framer-motion'
import { Check, Clock, Search, X } from 'lucide-react'
import { useI18n } from '../context'
import { cn } from '../lib/cn'
import { MiniGraph } from '../components/workflow/MiniGraph'
import { allCategories, bi, spanOf, DOCS, GRAPHS, WF_CATEGORY_LABEL, type WfCategory, type WfDoc } from '../components/workflow/model'
import { PublicBar } from '../components/workflow/PublicBar'

const EASE = [0.16, 1, 0.3, 1] as const
// A clean, typical workflow (schedule, check, AI explainer with a fallback model, branch, Slack) reads at a glance;
// the flagship WF-01 is a fan of 26 AI tool links at this size.
const SHOWCASE = GRAPHS.find((g) => g.id === 'WF-04')!

export default function Workflows() {
  return (
    <div className="min-h-screen">
      <PublicBar />
      <main className="mx-auto max-w-7xl px-4 pb-24 pt-28 sm:px-6 sm:pt-32 lg:px-8">
        <Hero />
        <Catalog />
      </main>
    </div>
  )
}

function Hero() {
  const { t, lang } = useI18n()
  const ref = useRef<HTMLDivElement>(null)
  const reduce = useReducedMotion()
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start start', 'end start'] })
  const scale = useTransform(scrollYProgress, [0, 1], [1, 0.9])
  const y = useTransform(scrollYProgress, [0, 1], [0, 60])
  const opacity = useTransform(scrollYProgress, [0, 0.9], [1, 0.25])
  const stats = useMemo(() => [
    { v: GRAPHS.length, l: t('wf.stat.workflows') },
    { v: GRAPHS.reduce((s, g) => s + g.nodes.length, 0), l: t('wf.stat.nodes') },
    { v: GRAPHS.filter((g) => g.nodes.some((n) => n.type === 'agent' || n.type === 'chainLlm')).length, l: t('wf.stat.ai') },
    { v: GRAPHS.filter((g) => g.nodes.some((n) => n.type === 'webhook')).length, l: t('wf.stat.webhooks') },
  ], [t])
  const big = DOCS.find((d) => d.id === SHOWCASE.id)!
  const [stage, setStage] = useState(-1)
  return (
    <section ref={ref} className="grid items-center gap-10 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] lg:gap-14">
      <div>
        <motion.h1 initial={reduce ? false : { opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.9, ease: EASE }}
          className="text-[clamp(2.6rem,4.8vw,4rem)] font-semibold leading-[0.98] tracking-[-0.045em] text-fg [text-wrap:balance]">{t('wf.hero.title')}</motion.h1>
        <motion.p initial={reduce ? false : { opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.9, delay: 0.08, ease: EASE }}
          className="mt-5 max-w-xl text-[17px] leading-relaxed text-slate-300 sm:text-[19px]">{t('wf.hero.sub')}</motion.p>
        <dl className="mt-9 grid max-w-xl grid-cols-2 gap-x-8 gap-y-5 sm:grid-cols-4">
          {stats.map((s) => (
            <div key={s.l} className="flex flex-col-reverse border-t border-line pt-3">
              <dt className="mt-1.5 text-[13px] leading-snug text-muted">{s.l}</dt>
              <dd className="num text-[30px] font-semibold leading-none tracking-[-0.03em] text-fg">{s.v}</dd>
            </div>
          ))}
        </dl>
      </div>
      <motion.div style={reduce ? undefined : { scale, y, opacity }} className="origin-top">
        <Link to={`/workflows/${big.id}`} className="glass group block !rounded-[28px] p-3 transition-[border-color] hover:border-primary/50 sm:p-4">
          <div className="overflow-hidden rounded-[20px] border border-line/60 bg-bg/40">
            <MiniGraph id={big.id} scrub={false} play onStage={setStage} className="dotgrid aspect-[2/1] w-full px-4 py-3" />
            {/* The plain-language step the preview is on: the label that makes the diagram read. */}
            <div className="flex min-h-[5.25rem] items-center gap-3 border-t border-line/60 px-4 py-3" aria-hidden>
              <span className={cn('grid h-7 w-7 shrink-0 place-items-center rounded-full border font-mono text-[12px] transition-colors duration-500',
                stage >= 0 || stage === -2 ? 'border-primary bg-primary text-on-primary' : 'border-line text-muted')}>
                {stage >= 0 ? stage + 1 : stage === -2 ? <Check className="h-3.5 w-3.5" strokeWidth={3} /> : '·'}
              </span>
              <AnimatePresence mode="wait" initial={false}>
                <motion.div key={stage} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }} transition={{ duration: reduce ? 0 : 0.3, ease: EASE }} className="min-w-0">
                  <p className="text-[12px] text-muted">{stage >= 0 ? t('wf.cap.stage', { n: stage + 1, total: big.steps.length }) : stage === -2 ? t('wf.hero.done') : t('wf.log.ready')}</p>
                  <p className="text-[14.5px] font-semibold leading-snug text-fg">{stage >= 0 ? bi(big.steps[stage].title, lang) : bi(big.trigger, lang)}</p>
                </motion.div>
              </AnimatePresence>
            </div>
          </div>
          <div className="flex items-center justify-between gap-3 px-2 pb-1 pt-3.5">
            <div className="min-w-0">
              <p className="truncate text-[15px] font-semibold text-fg">{bi(big.title, lang)}</p>
              <p className="text-[13px] text-muted">{t('wf.hero.biggest', { n: SHOWCASE.nodes.length })}</p>
            </div>
            <span className="btn-primary !h-9 shrink-0">{t('wf.hero.watch')}</span>
          </div>
        </Link>
      </motion.div>
    </section>
  )
}

function Catalog() {
  const { t, lang } = useI18n()
  const [q, setQ] = useState('')
  const [cat, setCat] = useState<WfCategory | 'all'>('all')
  const groups = useMemo(() => {
    const s = q.trim().toLowerCase()
    const hit = (d: WfDoc) => !s || [d.id, d.title.en, d.title.ar, d.summary.en, d.summary.ar, d.trigger.en, d.trigger.ar].some((x) => x.toLowerCase().includes(s))
    return allCategories().filter((g) => cat === 'all' || g.cat === cat).map((g) => ({ ...g, docs: g.docs.filter(hit) })).filter((g) => g.docs.length)
  }, [q, cat])
  const total = groups.reduce((s, g) => s + g.docs.length, 0)
  return (
    <section className="mt-20 sm:mt-28" aria-labelledby="wf-cat-h">
      <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <h2 id="wf-cat-h" className="text-[clamp(1.8rem,3.2vw,2.6rem)] font-semibold tracking-[-0.035em] text-fg">{t('wf.cat.title')}</h2>
          <p className="mt-2 max-w-xl text-[16px] text-slate-300">{t('wf.cat.sub')}</p>
        </div>
        <label className="relative block w-full lg:w-80">
          <span className="sr-only">{t('wf.cat.search')}</span>
          <Search className="pointer-events-none absolute start-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('wf.cat.search')} className="input !h-11 !rounded-full !border-muted/60 !ps-10 !pe-10 !text-[15px]" />
          {q && <button type="button" onClick={() => setQ('')} aria-label={t('wf.cat.clear')} className="absolute end-2 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-full text-muted hover:bg-surface hover:text-fg"><X className="h-3.5 w-3.5" /></button>}
        </label>
      </div>
      <div role="radiogroup" aria-label={t('wf.cat.filter')} className="mt-6 flex gap-1.5 overflow-x-auto pb-1">
        {(['all', ...allCategories().map((g) => g.cat)] as const).map((c) => (
          <button key={c} type="button" role="radio" aria-checked={cat === c} onClick={() => setCat(c)}
            className={cn('shrink-0 rounded-full border px-3.5 py-1.5 text-[14px] transition-colors', cat === c ? 'border-fg bg-fg text-bg' : 'border-line bg-card/50 text-muted hover:text-fg')}>
            {c === 'all' ? t('common.all') : bi(WF_CATEGORY_LABEL[c], lang)}
          </button>
        ))}
      </div>
      <p className="sr-only" aria-live="polite">{t('wf.cat.count', { n: total })}</p>

      {groups.length === 0 && (
        <div className="mt-16 text-center">
          <p className="text-[17px] font-semibold text-fg">{t('wf.cat.none')}</p>
          <button type="button" onClick={() => { setQ(''); setCat('all') }} className="btn-ghost mt-4">{t('wf.cat.reset')}</button>
        </div>
      )}
      <div className="mt-10 space-y-16">
        {groups.map((g) => (
          <section key={g.cat} aria-labelledby={`cat-${g.cat}`}>
            <div className="flex items-baseline gap-3 border-b border-line/80 pb-3">
              <h3 id={`cat-${g.cat}`} className="text-[22px] font-semibold tracking-[-0.025em] text-fg">{bi(WF_CATEGORY_LABEL[g.cat], lang)}</h3>
              <span className="text-[14px] text-muted">{t('wf.cat.n', { n: g.docs.length })}</span>
            </div>
            <ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-6">
              {g.docs.map((d, i) => <Tile key={d.id} d={d} span={spanFor(g.docs.length, i)} />)}
            </ul>
          </section>
        ))}
      </div>
    </section>
  )
}

const LG_SPAN = { 2: 'lg:col-span-2', 3: 'lg:col-span-3', 6: 'lg:col-span-6' } as const
function spanFor(n: number, i: number) {
  const k = spanOf(n, i)
  return { col: LG_SPAN[k], big: k > 2 }
}

function Tile({ d, span }: { d: WfDoc; span: { col: string; big: boolean } }) {
  const { t, lang } = useI18n()
  const g = GRAPHS.find((x) => x.id === d.id)!
  return (
    <li className={span.col}>
      <Link to={`/workflows/${d.id}`} className="glass group flex h-full flex-col overflow-hidden !rounded-3xl transition-[transform,border-color,box-shadow] duration-500 ease-[cubic-bezier(.16,1,.3,1)] hover:-translate-y-1 hover:border-primary/45 hover:shadow-float">
        <MiniGraph id={d.id} className={cn('dotgrid border-b border-line/60 bg-bg/30 px-3 py-3', span.big ? 'h-48' : 'h-36')} />
        <div className="flex flex-1 flex-col p-5">
          <div className="flex items-center gap-2 text-[12.5px]">
            <span className="font-mono text-muted" dir="ltr">{d.id}</span>
            <span className="text-muted">{t('wf.nodes', { n: g.nodes.length })}</span>
          </div>
          <h4 className="mt-1.5 text-[18px] font-semibold leading-snug tracking-[-0.02em] text-fg group-hover:text-primary">{bi(d.title, lang)}</h4>
          <p className="mt-2 line-clamp-3 text-[14.5px] leading-relaxed text-slate-300">{bi(d.summary, lang)}</p>
          <p className="mt-auto flex items-start gap-2 pt-4 text-[13px] leading-snug text-muted"><Clock className="mt-0.5 h-3.5 w-3.5 shrink-0" /><span className="line-clamp-2">{bi(d.trigger, lang)}</span></p>
        </div>
      </Link>
    </li>
  )
}
