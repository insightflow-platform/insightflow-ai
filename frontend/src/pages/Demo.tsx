import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import {
  AlertTriangle, ArrowLeft, Check, ChevronLeft, ChevronRight, Languages, Maximize2, Minimize2, NotebookPen, Pause, Play, PlayCircle, RotateCcw, ShieldCheck, X,
} from 'lucide-react'
import { Logo } from '../components/Logo'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Skeleton } from '../components/ui/skeleton'
import { Tooltip, TooltipProvider } from '../components/ui/tooltip'
import { ErrorBoundary } from '../components/ErrorBoundary'
import { useFriendly } from '../components/legacy'
import { useI18n } from '../context'
import { cn } from '../lib/cn'
import { DEMOS } from '../demo/demos'
import { loadCatalogue, now } from '../demo/helpers'
import { pick, type Demo, type DemoCtx, type DemoStep, type StepResult } from '../demo/types'

const DWELL_MS = 7000

export function DemoChooser() {
  const { t, lang } = useI18n()
  return (
    <div className="min-h-screen px-5 py-10">
      <div className="mx-auto max-w-4xl">
        <div className="flex items-center justify-between"><Logo /><Link to="/app" className="btn-ghost"><ArrowLeft className="h-4 w-4 rtl:rotate-180" />{t('demo.exit')}</Link></div>
        <h1 className="mt-14 text-[clamp(2.25rem,4vw,3rem)] font-semibold leading-[1.05] tracking-[-0.035em] text-fg">{t('demo.chooseTitle')}</h1>
        <p className="mt-3 max-w-2xl text-[17px] text-muted">{t('demo.chooseSub')}</p>
        <div className="mt-10 grid gap-5 sm:grid-cols-2">
          {DEMOS.map((d, i) => (
            <motion.div key={d.id} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.08 }} whileHover={{ y: -3 }}>
              <Link to={`/demo/${d.id}`} className="glass flex h-full flex-col p-7 transition-colors hover:border-primary/50">
                <Badge tone={i === 0 ? 'cyan' : 'purple'}>{t('demo.n', { n: i + 1 })}</Badge>
                <h2 className="mt-5 text-[22px] font-semibold leading-snug tracking-[-0.02em] text-fg" dir="auto">{pick(d.title, lang)}</h2>
                <p className="mt-2 text-[15px] text-muted">{pick(d.subtitle, lang)}</p>
                <div className="mt-auto flex items-center justify-between pt-8 text-sm text-muted"><span>{t('demo.steps', { n: d.steps.length })}</span><span className="flex items-center gap-1.5 font-medium text-primary"><PlayCircle className="h-4 w-4" />{t('demo.start')}</span></div>
              </Link>
            </motion.div>
          ))}
        </div>
        <p className="mt-8 text-xs text-muted">{t('demo.honesty')}</p>
      </div>
    </div>
  )
}

function PipelineStrip({ demo, step, visited }: { demo: Demo; step: DemoStep; visited: Set<string> }) {
  const all = useMemo(() => Array.from(new Set(demo.steps.flatMap((s) => s.workflows))), [demo])
  return (
    <div className="flex flex-wrap items-center gap-2" aria-label="Workflows">
      {all.map((wf, i) => {
        const active = step.workflows.includes(wf)
        const done = !active && visited.has(wf)
        return (
          <div key={wf} className="flex items-center gap-2">
            <motion.span layout animate={{ scale: active ? 1.06 : 1 }} className={cn('relative inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium num', active ? 'border-primary bg-primary/15 text-fg' : done ? 'border-ok/30 bg-ok/10 text-emerald-300' : 'border-line bg-card text-muted')}>
              {active && <span className="absolute -inset-px animate-pulseDot rounded-md ring-2 ring-primary/50" />}
              {done && <Check className="h-3 w-3" />}{wf}
            </motion.span>
            {i < all.length - 1 && <span className="h-px w-3 bg-line" />}
          </div>
        )
      })}
    </div>
  )
}

function ResultView({ step, result, running }: { step: DemoStep; result?: StepResult; running: boolean }) {
  const { t, lang } = useI18n()
  const friendly = useFriendly()
  if (!result) {
    return running ? (
      <div className="space-y-3" role="status" aria-label={t('demo.running')}>
        <div className="flex items-center gap-2 text-sm text-muted"><span className="h-2 w-2 animate-pulseDot rounded-full bg-primary" />{t('demo.running')}</div>
        <Skeleton className="h-16" /><Skeleton className="h-24" />
      </div>
    ) : null
  }
  const tone = { ok: 'border-line', unavailable: 'border-warn/40 bg-warn/5', failed: 'border-crit/40 bg-crit/5', blocked: 'border-ok/40 bg-ok/5' }[result.status]
  const kv = result.kv && result.kv.length > 0 && (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {result.kv.map((r) => <div key={r.k} className="rounded-lg border border-line bg-bg/50 p-3"><div className="truncate text-[11px] text-muted">{r.k.replace(/_/g, ' ')}</div><div className="num mt-1 truncate text-sm font-semibold text-fg" title={r.v} dir="auto">{r.v}</div></div>)}
    </div>
  )
  const table = result.table && (
    <div className="overflow-x-auto rounded-lg border border-line">
      <table className="w-full min-w-max text-sm">
        <thead className="bg-card"><tr>{result.table.columns.map((c) => <th key={c} className="th">{c.replace(/_/g, ' ')}</th>)}</tr></thead>
        <tbody className="divide-y divide-line/60">{result.table.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className="td num">{v}</td>)}</tr>)}</tbody>
      </table>
    </div>
  )
  const timeline = result.timeline && result.timeline.length > 0 && (
    <ol className="space-y-3 border-s border-line ps-5">
      {result.timeline.map((e, i) => (
        <li key={i} className="relative">
          <span className={cn('absolute -start-[26px] top-1.5 h-2.5 w-2.5 rounded-full', e.tone === 'bad' ? 'bg-crit' : e.tone === 'warn' ? 'bg-warn' : 'bg-ok')} />
          <span className="num text-xs text-muted">{e.at}</span>
          <span className="ms-3 text-sm text-slate-200" dir="auto">{pick(e.label, lang)}</span>
          {e.flag && <Badge tone={e.flag === 'injected' ? 'amber' : 'purple'} className="ms-2 !py-0">{t(e.flag === 'injected' ? 'demo.injected' : 'demo.simulated')}</Badge>}
        </li>
      ))}
    </ol>
  )
  const panels = step.view === 'table' ? [table, kv, timeline] : step.view === 'timeline' ? [timeline, kv, table] : [kv, table, timeline]
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className={cn('space-y-4 rounded-xl border p-5', tone)}>
      <div className="flex flex-wrap items-center gap-2">
        {result.status === 'ok' && <Badge tone="green"><Check className="h-3 w-3" />{t('demo.done')}</Badge>}
        {result.status === 'blocked' && <Badge tone="green"><ShieldCheck className="h-3 w-3" />{t('demo.blocked')}</Badge>}
        {result.status === 'unavailable' && <Badge tone="amber"><AlertTriangle className="h-3 w-3" />{t('demo.unavailable')}</Badge>}
        {result.status === 'failed' && <Badge tone="red"><AlertTriangle className="h-3 w-3" />{t('demo.failed')}</Badge>}
        {result.flags?.map((f) => <Badge key={f} tone={f === 'injected' ? 'amber' : 'purple'}>{t(f === 'injected' ? 'demo.injected' : 'demo.simulated')}</Badge>)}
        {result.ms !== undefined && <span className="num text-xs text-muted">{result.ms} ms</span>}
      </div>
      <p className="text-base text-fg" dir="auto">{pick(result.summary, lang)}</p>
      {result.status === 'unavailable' && <p className="text-sm text-muted">{t('demo.unavailableHint')}</p>}
      {result.status === 'failed' && result.errorCode && <p className="text-sm text-rose-200">{friendly(result.errorCode)}</p>}
      {result.endpoints && result.status !== 'ok' && <div className="flex flex-wrap gap-2">{result.endpoints.map((e) => <code key={e} className="rounded bg-bg/70 px-2 py-1 text-xs text-cyan-100" dir="ltr">{e}</code>)}</div>}
      {panels.map((p, i) => p ? <div key={i}>{p}</div> : null)}
    </motion.div>
  )
}

function Player({ demo }: { demo: Demo }) {
  const { t, lang, setLang } = useI18n()
  const [idx, setIdx] = useState(0)
  const [results, setResults] = useState<Record<string, StepResult>>({})
  const [running, setRunning] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [notes, setNotes] = useState(true)
  const [full, setFull] = useState(false)
  const ctxRef = useRef<DemoCtx | null>(null)
  const ctlRef = useRef<AbortController | null>(null)
  const gen = useRef(0)
  const inflight = useRef(new Set<string>())
  const step = demo.steps[idx]
  const last = idx === demo.steps.length - 1

  const newCtx = useCallback(() => {
    ctlRef.current?.abort()
    ctlRef.current = new AbortController()
    gen.current += 1
    inflight.current.clear()
    ctxRef.current = { store: {}, signal: ctlRef.current.signal, lang, log: [] }
  }, [lang])
  useEffect(() => { newCtx(); return () => ctlRef.current?.abort() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Run the current step once per run generation.
  useEffect(() => {
    const ctx = ctxRef.current
    if (!ctx || results[step.id]) return
    const key = `${gen.current}:${step.id}`
    if (inflight.current.has(key)) return
    inflight.current.add(key)
    setRunning(true)
    const started = performance.now()
    step.run(ctx).then((res) => {
      if (ctxRef.current !== ctx) return
      const withMs: StepResult = { ...res, ms: Math.round(performance.now() - started) }
      ctx.log.push({ at: now(), label: { en: `${pick(step.title, 'en')}: ${res.status}`, ar: `${pick(step.title, 'ar')}: ${res.status}` }, tone: res.status === 'ok' || res.status === 'blocked' ? 'ok' : res.status === 'unavailable' ? 'warn' : 'bad', flag: res.flags?.[0] })
      setResults((r) => ({ ...r, [step.id]: withMs }))
    }).catch((e: unknown) => {
      if ((e as Error)?.name === 'AbortError' || ctxRef.current !== ctx) return
      setResults((r) => ({ ...r, [step.id]: { status: 'failed', summary: { en: 'The step could not complete', ar: 'تعذر إكمال الخطوة' }, errorCode: 'SERVER' } }))
    }).finally(() => { if (ctxRef.current === ctx) setRunning(false) })
  }, [step, results, idx])

  // Autoplay: wait for the result, dwell, then advance. Pausing cancels the pending advance.
  const done = !!results[step.id]
  useEffect(() => {
    if (!playing || !done) return
    if (last) { setPlaying(false); return }
    const id = window.setTimeout(() => setIdx((i) => Math.min(i + 1, demo.steps.length - 1)), DWELL_MS)
    return () => window.clearTimeout(id)
  }, [playing, done, last, idx, demo.steps.length])

  const go = useCallback((d: number) => setIdx((i) => Math.max(0, Math.min(demo.steps.length - 1, i + d))), [demo.steps.length])
  const reset = useCallback(() => { setPlaying(false); setResults({}); setIdx(0); setRunning(false); newCtx() }, [newCtx])
  const toggleFull = useCallback(async () => {
    try { if (document.fullscreenElement) await document.exitFullscreen(); else await document.documentElement.requestFullscreen() } catch { /* not allowed */ }
  }, [])
  useEffect(() => {
    const f = () => setFull(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', f)
    return () => document.removeEventListener('fullscreenchange', f)
  }, [])
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest('input,textarea,select')) return
      if (e.key === 'ArrowRight') go(lang === 'ar' ? -1 : 1)
      else if (e.key === 'ArrowLeft') go(lang === 'ar' ? 1 : -1)
      else if (e.key === ' ') { e.preventDefault(); setPlaying((p) => !p) }
      else if (e.key.toLowerCase() === 'n') setNotes((n) => !n)
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [go, lang])

  const [names, setNames] = useState<Record<string, string>>({})
  useEffect(() => { void loadCatalogue().then(setNames) }, [])
  const visited = useMemo(() => new Set(demo.steps.slice(0, idx).flatMap((s) => s.workflows)), [demo, idx])
  const overall = ((idx + (done ? 1 : 0.4)) / demo.steps.length) * 100

  return (
    <TooltipProvider>
      <div className="fixed inset-0 z-40 flex flex-col bg-bg">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line px-4">
          <Tooltip content={t('demo.exit')}><Link to="/demo" className="rounded-md p-2 text-muted hover:bg-surface hover:text-fg" aria-label={t('demo.exit')}><X className="h-4 w-4" /></Link></Tooltip>
          <div className="min-w-0 flex-1"><div className="truncate text-sm font-semibold text-fg" dir="auto">{pick(demo.title, lang)}</div><div className="num text-xs text-muted">{t('demo.stepOf', { i: idx + 1, n: demo.steps.length })}</div></div>
          <Button size="sm" variant={notes ? 'secondary' : 'ghost'} onClick={() => setNotes(!notes)} aria-pressed={notes}><NotebookPen className="h-4 w-4" /><span className="hidden sm:inline">{t('demo.notes')}</span></Button>
          <Button size="icon" variant="ghost" onClick={toggleFull} aria-label={t('demo.fullscreen')}>{full ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}</Button>
          <Button size="sm" variant="ghost" onClick={() => setLang(lang === 'en' ? 'ar' : 'en')} aria-label={t('layout.language')}><Languages className="h-4 w-4" />{lang === 'en' ? 'عربي' : 'EN'}</Button>
        </header>

        <div className="h-1 shrink-0 bg-surface" role="progressbar" aria-valuemin={0} aria-valuemax={demo.steps.length} aria-valuenow={idx + 1}>
          <motion.div className="h-full bg-primary" animate={{ width: `${overall}%` }} transition={{ duration: 0.4 }} />
        </div>
        <div className="flex shrink-0 gap-1 px-4 pt-3">
          {demo.steps.map((s, i) => <button key={s.id} onClick={() => setIdx(i)} aria-label={pick(s.title, lang)} title={pick(s.title, lang)} className={cn('h-1.5 flex-1 rounded-full transition-colors', i === idx ? 'bg-primary' : results[s.id] ? (results[s.id].status === 'ok' || results[s.id].status === 'blocked' ? 'bg-ok/60' : 'bg-warn/60') : 'bg-line hover:bg-slate-600')} />)}
        </div>

        <div className="shrink-0 px-4 py-3"><PipelineStrip demo={demo} step={step} visited={visited} /></div>

        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pb-4 lg:flex-row lg:overflow-hidden">
          <main className="min-w-0 flex-1 lg:overflow-y-auto lg:pe-2">
            <AnimatePresence mode="wait">
              <motion.div key={step.id} initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -16 }} transition={{ duration: 0.2 }} className="space-y-5">
                <div>
                  <div className="num text-xs font-semibold text-cyan">{String(idx + 1).padStart(2, '0')}</div>
                  <h2 className="mt-1 text-2xl font-semibold tracking-tight text-fg sm:text-3xl" dir="auto">{pick(step.title, lang)}</h2>
                  <p className="mt-3 max-w-2xl text-base text-slate-300" dir="auto">{pick(step.narration, lang)}</p>
                </div>
                <ErrorBoundary scope="widget" name={pick(step.title, lang)} resetKey={step.id}><ResultView step={step} result={results[step.id]} running={running} /></ErrorBoundary>
              </motion.div>
            </AnimatePresence>
          </main>
          <AnimatePresence initial={false}>
            {notes && (
              <motion.aside initial={{ opacity: 0, width: 0 }} animate={{ opacity: 1, width: 'auto' }} exit={{ opacity: 0, width: 0 }} className="shrink-0 overflow-hidden lg:w-80" aria-label={t('demo.notes')}>
                <div className="rounded-xl border border-line bg-card p-4 lg:w-80">
                  <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-muted"><NotebookPen className="h-3.5 w-3.5" />{t('demo.notes')}</div>
                  <p className="text-sm text-slate-300" dir="auto">{pick(step.presenter, lang)}</p>
                  <div className="mt-4 border-t border-line pt-3 text-xs text-muted">
                    <div className="mb-1 font-medium text-slate-400">{t('demo.workflows')}</div>
                    <div className="flex flex-wrap gap-1.5">{step.workflows.map((w) => <span key={w} className="rounded border border-line px-1.5 py-0.5"><span className="num">{w}</span>{names[w] && <span className="text-muted"> {names[w]}</span>}</span>)}</div>
                    <div className="mt-3 text-muted">{t('demo.keys')}</div>
                  </div>
                </div>
              </motion.aside>
            )}
          </AnimatePresence>
        </div>

        <footer className="flex shrink-0 items-center justify-center gap-2 border-t border-line bg-side/70 px-4 py-3">
          <Button variant="ghost" onClick={reset}><RotateCcw className="h-4 w-4" /><span className="hidden sm:inline">{t('demo.reset')}</span></Button>
          <Button variant="secondary" onClick={() => go(-1)} disabled={idx === 0} aria-label={t('demo.prev')}><ChevronLeft className="h-4 w-4 rtl:rotate-180" /><span className="hidden sm:inline">{t('demo.prev')}</span></Button>
          <Button variant="primary" onClick={() => setPlaying(!playing)} className="min-w-28">{playing ? <><Pause className="h-4 w-4" />{t('demo.pause')}</> : <><Play className="h-4 w-4" />{done && idx > 0 ? t('demo.resume') : t('demo.autoplay')}</>}</Button>
          <Button variant="secondary" onClick={() => go(1)} disabled={last} aria-label={t('demo.next')}><span className="hidden sm:inline">{t('demo.next')}</span><ChevronRight className="h-4 w-4 rtl:rotate-180" /></Button>
        </footer>
        {playing && done && !last && <motion.div key={`${idx}-dwell`} className="absolute inset-x-0 bottom-[60px] h-0.5 origin-left bg-cyan/70 rtl:origin-right" initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: DWELL_MS / 1000, ease: 'linear' }} />}
      </div>
    </TooltipProvider>
  )
}

export function DemoRoute() {
  const { id } = useParams()
  const demo = DEMOS.find((d) => d.id === id)
  if (!demo) return <Navigate to="/demo" replace />
  return <ErrorBoundary scope="page" name={`demo:${demo.id}`}><Player key={demo.id} demo={demo} /></ErrorBoundary>
}
