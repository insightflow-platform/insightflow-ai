import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { Check, Copy, Info, Pause, Play, RotateCcw, StepForward, SquareTerminal } from 'lucide-react'
import { useI18n } from '../../context'
import { cn } from '../../lib/cn'
import { NodePanel } from './NodePanel'
import { bi, DOCS, nodeLine, WF_CATEGORY_LABEL, type Model, type Scenario } from './model'
import { SPEEDS, useReplay, type Replay } from './useReplay'
import { WorkflowGraph } from './WorkflowGraph'

const EASE = [0.16, 1, 0.3, 1] as const

export function WorkflowDetail({ m, linkBase, aside }: { m: Model; linkBase: string; aside?: ReactNode }) {
  const { t, lang } = useI18n()
  const r = useReplay(m)
  const [selected, setSelected] = useState<string | null>(null)
  const reduce = useReducedMotion()
  const stageRef = useRef<HTMLDivElement>(null)
  const autoplayed = useRef(false)

  // Play once by itself the first time the graph is mostly on screen.
  useEffect(() => {
    autoplayed.current = false
    setSelected(null)
  }, [m.id])
  useEffect(() => {
    const el = stageRef.current
    if (!el || reduce) return
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting && !autoplayed.current) { autoplayed.current = true; r.play() }
    }, { threshold: 0.55 })
    io.observe(el)
    return () => io.disconnect()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m.id, reduce])

  const d = m.doc
  const related = [...new Set([...d.connects, ...m.g.calls, ...DOCS.filter((x) => x.connects.includes(d.id)).map((x) => x.id)])].filter((x) => x !== d.id).sort()

  return (
    <div className="space-y-10 lg:space-y-14">
      {/* Header */}
      <header className="grid gap-x-14 gap-y-9 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <div>
          <div className="flex flex-wrap items-center gap-2 text-[13px]">
            <span className="rounded-full border border-line bg-card/60 px-2.5 py-0.5 font-mono text-[12px] text-fg" dir="ltr">{d.id}</span>
            <span className="rounded-full bg-primary/10 px-2.5 py-0.5 font-medium text-primary">{bi(WF_CATEGORY_LABEL[d.category], lang)}</span>
            <span className="text-muted">{t('wf.nodes', { n: m.g.nodes.length })}</span>
          </div>
          <h1 className="mt-4 text-[clamp(2.3rem,4.8vw,3.9rem)] font-semibold leading-[1.0] tracking-[-0.045em] text-fg [text-wrap:balance]">{bi(d.title, lang)}</h1>
          <p className="mt-4 max-w-xl text-[17px] leading-relaxed text-slate-300 lg:text-[19px]">{bi(d.summary, lang)}</p>
          {related.length > 0 && (
            <div className="mt-6 flex flex-wrap items-center gap-2">
              <span className="me-1 text-[13px] font-medium text-muted">{t('wf.worksWith')}</span>
              {related.map((x) => {
                const o = DOCS.find((y) => y.id === x)
                return (
                  <Link key={x} to={`${linkBase}/${x}`} className="group inline-flex items-center gap-2 rounded-full border border-line bg-card/60 py-1 pe-3 ps-1.5 text-[13.5px] text-fg backdrop-blur transition-colors hover:border-primary/60">
                    <span className="rounded-full bg-surface px-2 py-0.5 font-mono text-[11.5px] text-muted group-hover:text-primary" dir="ltr">{x}</span>
                    {o ? bi(o.title, lang) : x}
                  </Link>
                )
              })}
            </div>
          )}
        </div>
        <dl className="divide-y divide-line/70 self-end border-y border-line/70">
          <div className="grid gap-1 py-4 sm:grid-cols-[8.5rem_minmax(0,1fr)] sm:gap-4">
            <dt className="text-[13px] font-medium text-muted">{t('wf.when')}</dt>
            <dd className="text-[15px] leading-relaxed text-fg">{bi(d.trigger, lang)}</dd>
          </div>
          <div className="grid gap-1 py-4 sm:grid-cols-[8.5rem_minmax(0,1fr)] sm:gap-4">
            <dt className="text-[13px] font-medium text-muted">{t('wf.produces')}</dt>
            <dd>
              <ul className="space-y-1 text-[15px] leading-relaxed text-fg">
                {d.outputs.map((o, i) => <li key={i} className="flex gap-2.5"><span className="mt-[0.72em] h-[2px] w-2.5 shrink-0 rounded-full bg-primary/70" aria-hidden />{bi(o, lang)}</li>)}
              </ul>
            </dd>
          </div>
          <div className="grid gap-1 py-4 sm:grid-cols-[8.5rem_minmax(0,1fr)] sm:gap-4">
            <dt className="text-[13px] font-medium text-muted">{t('wf.why')}</dt>
            <dd className="text-[15px] leading-relaxed text-fg">{bi(d.why, lang)}</dd>
          </div>
        </dl>
        {aside && <div className="lg:col-span-2">{aside}</div>}
      </header>

      {/* Replay */}
      <section aria-labelledby="wf-run-h" className="glass overflow-hidden !rounded-[28px]">
        <div className="flex flex-col gap-4 border-b border-line/70 p-4 sm:p-5 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0">
            <h2 id="wf-run-h" className="text-[22px] font-semibold tracking-[-0.03em] text-fg">{t('wf.run.title')}</h2>
            <p className="mt-1 flex items-start gap-1.5 text-[13.5px] text-muted"><Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />{t('wf.run.honest')}</p>
          </div>
          <Controls r={r} />
        </div>
        <Paths m={m} r={r} />
        <div ref={stageRef} className="relative h-[380px] sm:h-[480px] lg:h-[520px]">
          <WorkflowGraph m={m} nodeStatus={r.nodeStatus} edgeStatus={r.edgeStatus} selected={selected} onSelect={setSelected}
            focus={r.pos >= 0 && r.pos < r.ticks.length ? (r.ticks[r.pos].nodes.find((n) => !m.parentOf.has(n)) ?? r.ticks[r.pos].nodes[0]) : null}
            path={r.tr.order} phase={r.pos < 0 ? 'idle' : r.finished ? 'done' : 'run'} panelOpen={!!selected} />
          {!selected && <Legend />}
          <AnimatePresence>
            {selected && (
              <motion.div key="panel" className="absolute inset-x-2 bottom-2 top-auto z-10 max-h-[80%] sm:inset-x-auto sm:end-3 sm:top-3 sm:bottom-3 sm:max-h-none sm:w-[360px]"
                initial={{ opacity: 0, y: 16, filter: 'blur(4px)' }} animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }} exit={{ opacity: 0, y: 12, filter: 'blur(4px)' }}
                transition={{ duration: reduce ? 0 : 0.35, ease: EASE }}>
                <NodePanel m={m} id={selected} onClose={() => setSelected(null)} onSelect={setSelected} className="h-full" />
              </motion.div>
            )}
          </AnimatePresence>
        </div>
        <Caption m={m} r={r} />
        <div className="grid border-t border-line/70 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
          <Steps m={m} r={r} onSelect={setSelected} />
          <RunLog m={m} r={r} />
        </div>
      </section>

      {m.webhook && d.sample !== undefined && <TryIt m={m} />}
    </div>
  )
}

function Controls({ r }: { r: Replay }) {
  const { t } = useI18n()
  return (
    <div className="flex items-center gap-1.5 sm:flex-wrap sm:gap-2">
      <div role="group" aria-label={t('wf.run.speed')} className="flex items-center rounded-full border border-line bg-card/50 p-0.5">
        {SPEEDS.map((s) => (
          <button key={s} type="button" onClick={() => r.setSpeed(s)} aria-pressed={r.speed === s}
            className={cn('num h-8 rounded-full px-2 text-[12.5px] sm:px-2.5 font-medium transition-colors', r.speed === s ? 'bg-fg text-bg' : 'text-muted hover:text-fg')}>{s}x</button>
        ))}
      </div>
      <button type="button" onClick={r.reset} className="btn-ghost !h-9 !px-3" aria-label={t('wf.run.reset')} title={t('wf.run.reset')}><RotateCcw className="h-4 w-4" /></button>
      <button type="button" onClick={r.step} className="btn-ghost !h-9 !px-3 sm:!px-3.5" aria-label={t('wf.run.step')}><StepForward className="h-4 w-4" /><span className="hidden sm:inline">{t('wf.run.step')}</span></button>
      {r.playing
        ? <button type="button" onClick={r.pause} className="btn-primary !h-9 whitespace-nowrap !px-4 sm:min-w-[7.5rem]"><Pause className="h-4 w-4" />{t('wf.run.pause')}</button>
        : <button type="button" onClick={r.play} className="btn-primary !h-9 whitespace-nowrap !px-4 sm:min-w-[7.5rem]"><Play className="h-4 w-4" />{r.finished ? t('wf.run.again') : r.pos >= 0 ? t('wf.run.resume') : t('wf.run.play')}</button>}
    </div>
  )
}

// Node names are English inside Arabic sentences: isolate them so the bidi algorithm keeps them whole.
const iso = (s?: string) => `\u2068${s ?? ''}\u2069`

function scenarioText(raw: Scenario, t: ReturnType<typeof useI18n>['t']) {
  const sc = { ...raw, node: iso(raw.node), target: iso(raw.target) }
  const lbl = sc.label === 'true' ? t('wf.edge.yes') : sc.label === 'false' ? t('wf.edge.no') : sc.label ?? ''
  switch (sc.kind) {
    case 'main': return { title: t('wf.sc.main'), note: t('wf.sc.mainNote') }
    case 'branch': return { title: t('wf.sc.branch', { node: sc.node ?? '', label: lbl }), note: t('wf.sc.branchNote', { node: sc.node ?? '', label: lbl, target: sc.target ?? '' }) }
    case 'fallback': return { title: t('wf.sc.fallback'), note: t('wf.sc.fallbackNote', { node: sc.node ?? '', target: sc.target ?? '' }) }
    case 'error': return { title: t('wf.sc.error', { node: sc.node ?? '' }), note: t('wf.sc.errorNote', { node: sc.node ?? '', target: sc.target ?? '' }) }
  }
}

function Paths({ m, r }: { m: Model; r: Replay }) {
  const { t } = useI18n()
  if (m.g.triggers.length < 2 && r.scenarios.length < 2) return null
  // On phones each picker is one swipeable line, so the graph stays near the top of the screen.
  const row = 'flex items-center gap-2'
  const chips = '-my-1 flex min-w-0 flex-1 gap-1.5 overflow-x-auto py-1 [scrollbar-width:none] sm:flex-wrap'
  return (
    <div className="space-y-2.5 border-b border-line/70 px-4 py-3 sm:px-5">
      {m.g.triggers.length > 1 && (
        <div className={row}>
          <span className="w-[4.5rem] shrink-0 text-[13px] text-muted sm:w-24">{t('wf.run.startFrom')}</span>
          <div role="radiogroup" aria-label={t('wf.run.startFrom')} className={chips}>
            {m.g.triggers.map((tr) => (
              <button key={tr} type="button" role="radio" aria-checked={r.trigger === tr} onClick={() => r.setTrigger(tr)} dir="ltr"
                className={cn('h-8 shrink-0 whitespace-nowrap rounded-full border px-3 text-[13px] transition-colors', r.trigger === tr ? 'border-primary bg-primary/10 text-fg' : 'border-line text-muted hover:text-fg')}>{tr}</button>
            ))}
          </div>
        </div>
      )}
      {r.scenarios.length > 1 && (
        <div className={row}>
          <span className="w-[4.5rem] shrink-0 text-[13px] text-muted sm:w-24">{t('wf.run.path')}</span>
          <div role="radiogroup" aria-label={t('wf.run.path')} className={chips}>
            {r.scenarios.map((sc) => {
              const on = r.scenario.key === sc.key
              const tone = sc.kind === 'error' ? 'border-crit bg-crit/10' : sc.kind === 'fallback' ? 'border-warn bg-warn/10' : 'border-primary bg-primary/10'
              return (
                <button key={sc.key} type="button" role="radio" aria-checked={on} onClick={() => r.setScenario(sc.key)}
                  className={cn('h-8 shrink-0 whitespace-nowrap rounded-full border px-3 text-[13px] transition-colors', on ? `${tone} text-fg` : 'border-line text-muted hover:text-fg')}>
                  {scenarioText(sc, t).title}
                </button>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}

function Steps({ m, r, onSelect }: { m: Model; r: Replay; onSelect: (id: string) => void }) {
  const { t, lang } = useI18n()
  const doneStages = new Set(r.ticks.slice(0, Math.max(0, r.pos)).map((x) => x.stage))
  return (
    <div className="border-b border-line/70 p-3 sm:p-4 lg:border-b-0 lg:border-e">
    <h3 className="px-1.5 pb-2 pt-1 text-[14px] font-semibold text-fg">{t('wf.steps')}</h3>
    <ol className="space-y-1" aria-label={t('wf.steps')}>
      {m.doc.steps.map((s, i) => {
        const current = r.stage === i
        const onPath = r.stagesOnPath.has(i)
        const done = r.finished ? onPath : doneStages.has(i) && !current
        const skipped = r.pos >= 0 && !onPath
        return (
          <li key={i} className={cn('relative rounded-2xl border p-3.5 transition-[background-color,border-color,opacity] duration-500',
            current ? 'border-primary/50 bg-primary/[0.07]' : 'border-transparent', skipped && 'opacity-45')} aria-current={current ? 'step' : undefined}>
            <div className="flex items-start gap-3">
              <span className={cn('mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border font-mono text-[11px] transition-colors duration-500',
                current ? 'border-primary bg-primary text-on-primary' : done ? 'border-primary/60 text-primary' : 'border-line text-muted')}>
                {done ? <Check className="h-3 w-3" strokeWidth={3} /> : i + 1}
              </span>
              <div className="min-w-0 flex-1">
                <h3 className="text-[15px] font-semibold leading-snug tracking-[-0.01em] text-fg">{bi(s.title, lang)}</h3>
                {skipped && <p className="mt-0.5 text-[12.5px] text-muted">{t('wf.step.skipped')}</p>}
                <p className={cn('mt-1 text-[13.5px] leading-relaxed text-slate-300', !current && 'line-clamp-2')}>{bi(s.detail, lang)}</p>
                {current && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5" dir="ltr">
                    {s.nodes.map((n) => {
                      const st = r.nodeStatus(n)
                      return (
                        <button key={n} type="button" onClick={() => onSelect(n)}
                          className={cn('rounded-full border px-2 py-0.5 text-[11.5px] transition-colors', st === 'active' ? 'border-primary bg-primary/15 text-fg' : st === 'done' ? 'border-primary/40 text-fg' : 'border-line text-muted')}>{n}</button>
                      )
                    })}
                  </div>
                )}
              </div>
            </div>
          </li>
        )
      })}
    </ol>
    </div>
  )
}

function RunLog({ m, r }: { m: Model; r: Replay }) {
  const { t, lang } = useI18n()
  const box = useRef<HTMLDivElement>(null)
  const shown = r.ticks.slice(0, Math.min(r.pos + 1, r.ticks.length))
  useEffect(() => { const el = box.current; if (el) el.scrollTop = el.scrollHeight }, [r.pos])
  let last = -1
  return (
    <div className="flex min-h-0 flex-col lg:max-h-[640px]">
      <div className="flex items-center justify-between gap-3 px-4 pt-4 sm:px-5 sm:pt-5">
        <h3 className="flex items-center gap-2 text-[14px] font-semibold text-fg"><SquareTerminal className="h-4 w-4 text-muted" />{t('wf.log.title')}</h3>
        <span className="text-[12.5px] text-muted">{r.pos < 0 ? t('wf.log.ready') : r.finished ? t('wf.log.done', { n: r.tr.order.length, s: r.stagesOnPath.size }) : t('wf.log.running', { s: r.stage + 1 })}</span>
      </div>
      <div ref={box} className="mt-2 h-60 overflow-y-auto px-4 pb-4 font-mono lg:h-auto lg:min-h-0 lg:flex-1 text-[12px] leading-[1.75] sm:px-5" aria-live="polite">
        {shown.length === 0 && <p className="font-sans text-[13.5px] text-muted">{t('wf.log.empty')}</p>}
        {shown.map((tk, i) => {
          const head = tk.stage !== last
          last = tk.stage
          return (
            <div key={i}>
              {head && <div className="mt-1.5 font-sans text-[12.5px] font-semibold text-fg">{tk.stage + 1}. {bi(m.doc.steps[tk.stage].title, lang)}</div>}
              {tk.nodes.map((n) => {
                const dec = r.tr.decisions.get(n)
                const failed = r.scenario.fail === n
                return (
                  <div key={n} dir="ltr" className="flex flex-wrap gap-x-3 text-start">
                    <span className={cn(m.errNodes.has(n) ? 'text-crit' : 'text-primary')}>{n}</span>
                    <span className="text-muted">{nodeLine(m, n)}</span>
                    {failed && <span className="text-crit">{t('wf.log.failed')}</span>}
                    {dec && !failed && <span className="text-fg">{t('wf.log.took', { label: dec === 'true' ? t('wf.edge.yes') : dec === 'false' ? t('wf.edge.no') : dec })}</span>}
                  </div>
                )
              })}
            </div>
          )
        })}
      </div>
    </div>
  )
}

/** Subtitle docked under the graph: the current stage in plain language, so the story reads while it plays.
 *  It never covers the graph, and keeps its height between idle, running and finished. */
function Caption({ m, r }: { m: Model; r: Replay }) {
  const { t, lang } = useI18n()
  const reduce = useReducedMotion()
  const st = r.stage >= 0 ? m.doc.steps[r.stage] : null
  const sc = scenarioText(r.scenario, t)
  const doneStages = new Set(r.ticks.slice(0, Math.max(0, r.pos)).map((x) => x.stage))
  const key = st ? `s${r.stage}` : r.finished ? 'done' : `idle-${r.scenario.key}`
  const label = st ? t('wf.cap.stage', { n: r.stage + 1, total: m.doc.steps.length })
    : r.finished ? t('wf.log.done', { n: r.tr.order.length, s: r.stagesOnPath.size }) : t('wf.log.ready')
  const title = st ? bi(st.title, lang) : r.finished ? t('wf.produces') : sc.title
  const body = st ? bi(st.detail, lang) : r.finished ? m.doc.outputs.map((o) => bi(o, lang)).join(' · ') : sc.note
  return (
    <div className="border-t border-line/70 px-4 py-3.5 sm:px-5" aria-live="polite">
      <div className="flex gap-1" aria-hidden>
        {m.doc.steps.map((_, i) => {
          const on = r.stagesOnPath.has(i)
          const fill = r.finished ? on : doneStages.has(i) && r.stage !== i
          return (
            <span key={i} className={cn('relative h-1 flex-1 overflow-hidden rounded-full', on ? 'bg-fg/10' : 'bg-fg/[0.04]')}>
              <span className={cn('absolute inset-0 origin-left rounded-full bg-primary transition-transform duration-700 ease-[cubic-bezier(.16,1,.3,1)] rtl:origin-right',
                fill ? 'scale-x-100' : r.stage === i ? 'scale-x-50' : 'scale-x-0')} />
            </span>
          )
        })}
      </div>
      <div className="relative mt-3 min-h-[4.75rem] sm:min-h-[4.25rem]">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={key}
            initial={{ opacity: 0, y: 8, filter: 'blur(3px)' }} animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
            exit={{ opacity: 0, y: -4, filter: 'blur(2px)', transition: { duration: reduce ? 0 : 0.14 } }}
            transition={{ duration: reduce ? 0 : 0.3, ease: EASE }}
            className="sm:grid sm:grid-cols-[minmax(0,15rem)_minmax(0,1fr)] sm:gap-6">
            <div>
              <p className={cn('text-[12.5px] font-medium', st || r.finished ? 'text-primary' : 'text-muted')}>{label}</p>
              <p className="mt-0.5 text-[17px] font-semibold leading-snug tracking-[-0.015em] text-fg">{title}</p>
            </div>
            <p className="mt-1 line-clamp-3 text-[14px] leading-relaxed text-slate-300 sm:mt-0 sm:self-center">{body}</p>
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  )
}

function Legend() {
  const { t } = useI18n()
  const item = (cls: string, label: string) => (
    <span className="flex items-center gap-1.5"><svg width="22" height="6" aria-hidden><line x1="0" y1="3" x2="22" y2="3" className={cls} /></svg>{label}</span>
  )
  return (
    <div className="pointer-events-none absolute right-3 top-3 hidden flex-wrap gap-x-3.5 gap-y-1 rounded-full border border-line/70 bg-card/70 px-3 py-1.5 text-[11.5px] text-muted backdrop-blur md:flex">
      {item('wf-edge', t('wf.legend.flow'))}
      {item('wf-edge role-ai', t('wf.legend.ai'))}
      {item('wf-edge role-fallback', t('wf.legend.fallback'))}
      {item('wf-edge role-error', t('wf.legend.error'))}
    </div>
  )
}

function TryIt({ m }: { m: Model }) {
  const { t } = useI18n()
  const [copied, setCopied] = useState<string | null>(null)
  const base = (localStorage.getItem('insightflow.n8nUrl') || '').replace(/\/+$/, '') || 'https://<your-n8n-host>'
  const sample = m.doc.sample ?? '{}'
  const curl = `curl -X ${m.webhook!.method} "${base}${m.webhook!.path}" \\\n  -H "Content-Type: application/json" \\\n  -H "X-InsightFlow-Secret: $N8N_WEBHOOK_SECRET" \\\n  -d '${sample.replace(/\n\s*/g, ' ')}'`
  const copy = async (k: string, s: string) => {
    try { await navigator.clipboard.writeText(s); setCopied(k); window.setTimeout(() => setCopied(null), 1600) } catch { /* clipboard blocked */ }
  }
  const Block = ({ k, label, body }: { k: string; label: string; body: string }) => (
    <div className="min-w-0">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-[13px] font-medium text-muted">{label}</h3>
        <button type="button" onClick={() => copy(k, body)} className="btn-ghost !h-8 !px-3 !text-[12.5px]">
          {copied === k ? <Check className="h-3.5 w-3.5 text-ok" /> : <Copy className="h-3.5 w-3.5" />}{copied === k ? t('common.copied') : t('common.copy')}
        </button>
      </div>
      <pre dir="ltr" className="mt-2 overflow-x-auto rounded-2xl border border-line/70 bg-surface/50 p-4 text-start font-mono text-[12.5px] leading-relaxed text-fg">{body}</pre>
    </div>
  )
  return (
    <section aria-labelledby="wf-try-h" className="grid gap-6 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:gap-10">
      <div>
        <h2 id="wf-try-h" className="text-[clamp(1.6rem,2.6vw,2.1rem)] font-semibold tracking-[-0.03em] text-fg">{t('wf.try.title')}</h2>
        <p className="mt-3 max-w-md text-[15px] leading-relaxed text-slate-300">{t('wf.try.body', { path: m.webhook!.path })}</p>
        <p className="mt-4 max-w-md rounded-2xl border border-warn/30 bg-warn/[0.07] p-3.5 text-[13.5px] leading-relaxed text-fg">{t('wf.try.live')}</p>
      </div>
      <div className="glass space-y-5 p-4 sm:p-5">
        <Block k="body" label={t('wf.try.sample')} body={sample} />
        <Block k="curl" label={t('wf.try.curl')} body={curl} />
      </div>
    </section>
  )
}
