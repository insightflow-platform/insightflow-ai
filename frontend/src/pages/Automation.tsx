import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from 'recharts'
import { ArrowLeft, Bot, CheckCircle2, Clock, ExternalLink, Globe, Link2Off, Play, PlugZap, XCircle } from 'lucide-react'
import { api } from '../api'
import { SkeletonBlock, useAction, usePoll } from '../components/bits'
import { axisProps, C, ChartBox, LegendDots, tip } from '../components/charts'
import { Badge, Card, Empty, ErrorBanner, PageHeader, Table, type Tone } from '../components/legacy'
import { Button } from '../components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../components/ui/dialog'
import { Select } from '../components/ui/select'
import { MiniGraph } from '../components/workflow/MiniGraph'
import { allCategories, bi, docOf, spanOf, modelOf, WF_CATEGORY_LABEL, type WfDoc } from '../components/workflow/model'
import { WorkflowDetail } from '../components/workflow/WorkflowDetail'
import { useAuth, useI18n } from '../context'
import { cn } from '../lib/cn'
import { dateTime, num, plainPct, shortDay } from '../format'
import type { AutomationOverview, N8nApi, Workflow } from '../types'

const AutomationMap = lazy(() => import('./AutomationMap'))
const runTone = (s: string): Tone => (s === 'success' ? 'green' : s === 'error' ? 'red' : 'amber')
export const n8nBase = () => (localStorage.getItem('insightflow.n8nUrl') || '').replace(/\/+$/, '')
const useOverview = () => usePoll(() => api.get<AutomationOverview>('/automation/overview'), 10000)

function LiveStamp({ at, error }: { at: Date | null; error: boolean }) {
  const { t } = useI18n()
  return (
    <span className={cn('text-[13px]', error ? 'text-crit' : 'text-muted')}>
      {error ? t('wf.app.offline') : at ? t('wf.app.updated', { time: at.toLocaleTimeString('en-GB', { hour12: false }) }) : t('auto.live')}
    </span>
  )
}

export default function Automation() {
  const { t } = useI18n()
  const poll = useOverview()
  const d = poll.data
  return (
    <>
      <PageHeader title={t('auto.title')} subtitle={t('auto.subtitle')}
        actions={<>{d && <Badge tone="purple"><Bot className="h-3.5 w-3.5" />{t('auto.engine')}: <span className="font-semibold">{d.agent_engine}</span></Badge>}<LiveStamp at={poll.at} error={poll.error} /></>} />
      {poll.error && !d && <ErrorBanner message="NETWORK" />}
      {!d && !poll.error && <SkeletonBlock rows={3} h="h-40" />}
      {d && <Overview d={d} />}
      {!d && poll.error && <div className="mt-6"><Catalogue live={null} n8n={null} /></div>}
    </>
  )
}

function Overview({ d }: { d: AutomationOverview }) {
  const { t } = useI18n()
  const totals = [
    { l: t('auto.totalRuns'), v: num(d.totals.runs), c: 'text-fg' },
    { l: t('auto.successful'), v: num(d.totals.success), c: 'text-ok' },
    { l: t('auto.failed'), v: num(d.totals.errors), c: d.totals.errors ? 'text-crit' : 'text-fg' },
    { l: t('auto.successRate'), v: d.totals.success_rate === null ? '-' : plainPct(d.totals.success_rate), c: 'text-fg' },
  ]
  return (
    <div className="space-y-6">
      <dl className="glass grid grid-cols-2 divide-line/70 md:grid-cols-4 md:divide-x rtl:md:divide-x-reverse">
        {totals.map((x) => (
          <div key={x.l} className="flex flex-col-reverse p-5">
            <dt className="mt-1 text-[13px] text-muted">{x.l}</dt>
            <dd className={`num text-[28px] font-semibold tracking-[-0.03em] ${x.c}`}>{x.v}</dd>
          </div>
        ))}
      </dl>
      <Card title={t('auto.map')} subtitle={t('wf.app.mapSub')} bodyClass="!p-0">
        <Suspense fallback={<div className="p-5"><SkeletonBlock rows={1} h="h-72" /></div>}><AutomationMap workflows={d.workflows} /></Suspense>
      </Card>
      <Catalogue live={d.workflows} n8n={d.n8n_api} />
      <div className="grid gap-4 xl:grid-cols-[3fr_2fr]">
        <LiveFeed runs={d.recent_runs} />
        <div className="space-y-4">
          <Card title={t('auto.runsByDay')} action={<LegendDots items={[{ label: t('auto.successful'), color: C.green }, { label: t('auto.failed'), color: C.rose }]} />}>
            {d.runs_by_day.length === 0 ? <Empty title={t('auto.noRuns')} /> : (
              <ChartBox height={180}>
                <BarChart data={d.runs_by_day} margin={{ left: 0, right: 8, top: 8 }}>
                  <CartesianGrid stroke={C.grid} vertical={false} /><XAxis dataKey="day" tickFormatter={shortDay} {...axisProps} /><YAxis allowDecimals={false} {...axisProps} width={32} />
                  {tip((v) => num(v), shortDay)}
                  <Bar dataKey="success" name={t('auto.successful')} stackId="r" fill={C.green} /><Bar dataKey="error" name={t('auto.failed')} stackId="r" fill={C.rose} radius={[6, 6, 0, 0]} />
                </BarChart>
              </ChartBox>
            )}
          </Card>
          <Card title={t('auto.channels')} subtitle={t('auto.channelsSub')}>
            {d.channels.length === 0 ? <Empty title={t('common.noData')} /> : (
              <Table>
                <thead><tr><th className="th">{t('audit.channel')}</th><th className="th">{t('auto.engine')}</th><th className="th text-end">{t('auto.requests')}</th></tr></thead>
                <tbody className="divide-y divide-line/60">{d.channels.map((c) => <tr key={`${c.channel}-${c.engine}`}><td className="td font-medium">{c.channel}</td><td className="td"><Badge tone="purple">{c.engine}</Badge></td><td className="td num text-end">{num(c.n)}</td></tr>)}</tbody>
              </Table>
            )}
          </Card>
        </div>
      </div>
      <N8n api={d.n8n_api} />
    </div>
  )
}

/** All 20 workflows grouped like the public explorer, with live numbers when the API has them. */
function Catalogue({ live, n8n }: { live: Workflow[] | null; n8n: N8nApi | null }) {
  const { t, lang } = useI18n()
  return (
    <section aria-labelledby="auto-cat-h" className="space-y-8 pt-2">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="auto-cat-h" className="text-[22px] font-semibold tracking-[-0.03em] text-fg">{t('wf.app.catalogue')}</h2>
          <p className="mt-1 text-[14px] text-muted">{t('wf.app.catalogueSub')}</p>
        </div>
        <Link to="/workflows" className="btn-ghost !h-9"><Globe className="h-4 w-4" />{t('wf.app.public')}</Link>
      </div>
      {allCategories().map((g) => (
        <div key={g.cat}>
          <h3 className="border-b border-line/70 pb-2 text-[15px] font-semibold text-fg">{bi(WF_CATEGORY_LABEL[g.cat], lang)}</h3>
          <ul className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-6">
            {g.docs.map((doc, i) => <WorkflowCard key={doc.id} span={XL_SPAN[spanOf(g.docs.length, i)]} doc={doc} w={live?.find((x) => x.id === doc.id)} n8n={n8n} />)}
          </ul>
        </div>
      ))}
    </section>
  )
}

const XL_SPAN = { 2: 'xl:col-span-2', 3: 'xl:col-span-3', 6: 'xl:col-span-6' } as const

function WorkflowCard({ doc, w, n8n, span }: { doc: WfDoc; w?: Workflow; n8n: N8nApi | null; span: string }) {
  const { t, lang } = useI18n()
  const { can } = useAuth()
  const [open, setOpen] = useState(false)
  const base = n8nBase()
  const remote = w ? n8n?.workflows?.find((x) => x.name === w.name) : undefined
  const link = base ? (remote ? `${base}/workflow/${remote.id}` : base) : null
  const rateTone = !w || w.success_rate === null ? 'text-muted' : w.success_rate >= 95 ? 'text-ok' : 'text-warn'
  return (
    <li className={cn(span, 'glass group relative flex flex-col overflow-hidden transition-[border-color,transform] duration-500 ease-[cubic-bezier(.16,1,.3,1)] hover:-translate-y-0.5 hover:border-primary/45')}>
      <MiniGraph id={doc.id} scrub={false} className="dotgrid h-24 border-b border-line/60 bg-bg/30 px-3 py-2" />
      <div className="flex flex-1 flex-col p-4">
        <span className="font-mono text-[12px] text-muted" dir="ltr">{doc.id}</span>
        <h4 className="mt-1 text-[16px] font-semibold leading-snug tracking-[-0.015em] text-fg">
          <Link to={`/app/automation/${doc.id}`} className="after:absolute after:inset-0 group-hover:text-primary">{bi(doc.title, lang)}</Link>
        </h4>
        <p className="mt-1.5 flex items-start gap-1.5 text-[13px] leading-snug text-muted"><Clock className="mt-0.5 h-3.5 w-3.5 shrink-0" /><span className="line-clamp-2">{bi(doc.trigger, lang)}</span></p>
        <dl className="mt-4 grid grid-cols-4 gap-2 border-t border-line/70 pt-3 text-center">
          {[
            { l: t('auto.runs'), v: w ? num(w.runs) : '-', c: 'text-fg' },
            { l: t('auto.failed'), v: w ? num(w.errors) : '-', c: w?.errors ? 'text-crit' : 'text-fg' },
            { l: t('auto.rate'), v: w && w.success_rate !== null ? plainPct(w.success_rate, 0) : '-', c: rateTone },
            { l: t('wf.app.avgMs'), v: w && w.avg_ms !== null ? num(w.avg_ms) : '-', c: 'text-fg' },
          ].map((x) => (
            <div key={x.l} className="flex flex-col-reverse"><dt className="text-[11.5px] text-muted">{x.l}</dt><dd className={`num text-[15px] font-semibold ${x.c}`}>{x.v}</dd></div>
          ))}
        </dl>
        <p className="mt-2.5 text-[12.5px] text-muted">{t('auto.lastRun')}: <span className="num">{w?.last_run ? dateTime(w.last_run) : t('auto.never')}</span></p>
        {(w && can('admin')) || link ? (
          <div className="relative z-10 mt-3 flex flex-wrap items-center gap-2">
            {w && can('admin') && <Button size="sm" variant="outline" onClick={() => setOpen(true)}><Play className="h-3.5 w-3.5" />{t('auto.logRun')}</Button>}
            {link && <a href={link} target="_blank" rel="noreferrer" className="btn-ghost !h-8 !px-3 text-xs"><ExternalLink className="h-3.5 w-3.5" />{t('auto.openN8n')}</a>}
          </div>
        ) : null}
      </div>
      {w && <LogRun w={w} open={open} onClose={() => setOpen(false)} />}
    </li>
  )
}

/** /app/automation/:id: the shared explorer plus the live numbers for this workflow. */
export function AutomationWorkflow() {
  const { id = '' } = useParams()
  const { t } = useI18n()
  const m = modelOf(id.toUpperCase())
  const poll = useOverview()
  useEffect(() => { window.scrollTo(0, 0) }, [id])
  if (!m) return <Navigate to="/app/automation" replace />
  const w = poll.data?.workflows.find((x) => x.id === m.id)
  const runs = (poll.data?.recent_runs ?? []).filter((r) => r.workflow === m.id).slice(0, 8)
  return (
    <div className="pb-16">
      <Link to="/app/automation" className="mb-6 inline-flex items-center gap-1.5 text-[14px] text-muted transition-colors hover:text-fg">
        <ArrowLeft className="h-4 w-4 rtl:-scale-x-100" />{t('auto.title')}
      </Link>
      <WorkflowDetail key={m.id} m={m} linkBase="/app/automation" aside={<LiveStats w={w} runs={runs} loading={!poll.data && !poll.error} error={poll.error && !poll.data} at={poll.at} />} />
    </div>
  )
}

function LiveStats({ w, runs, loading, error, at }: { w?: Workflow; runs: AutomationOverview['recent_runs']; loading: boolean; error: boolean; at: Date | null }) {
  const { t } = useI18n()
  return (
    <section aria-labelledby="wf-live-h" className="glass mt-9 grid gap-0 overflow-hidden lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
      <div className="border-b border-line/70 p-5 lg:border-b-0 lg:border-e">
        <div className="flex items-baseline justify-between gap-3">
          <h2 id="wf-live-h" className="text-[16px] font-semibold text-fg">{t('wf.app.live')}</h2>
          <LiveStamp at={at} error={error} />
        </div>
        {loading ? <SkeletonBlock rows={1} h="h-20" /> : (
          <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-4">
            {[
              { l: t('auto.runs'), v: w ? num(w.runs) : '-' },
              { l: t('auto.successRate'), v: w && w.success_rate !== null ? plainPct(w.success_rate) : '-' },
              { l: t('auto.lastRun'), v: w?.last_run ? dateTime(w.last_run) : t('auto.never') },
              { l: t('wf.app.avgMs'), v: w && w.avg_ms !== null ? `${num(w.avg_ms)} ms` : '-' },
            ].map((x) => (
              <div key={x.l} className="flex flex-col-reverse"><dt className="text-[12.5px] text-muted">{x.l}</dt><dd className="num text-[20px] font-semibold tracking-[-0.02em] text-fg">{x.v}</dd></div>
            ))}
          </dl>
        )}
      </div>
      <div className="p-5">
        <h3 className="text-[14px] font-semibold text-fg">{t('wf.app.recent')}</h3>
        {runs.length === 0 ? <p className="mt-3 text-[13.5px] text-muted">{error ? t('wf.app.offlineHint') : t('wf.app.noRuns')}</p> : (
          <ul className="mt-3 divide-y divide-line/60">
            {runs.map((r) => (
              <li key={r.run_id} className="flex items-center gap-3 py-2 text-[13px]">
                {r.status === 'success' ? <CheckCircle2 className="h-4 w-4 shrink-0 text-ok" /> : <XCircle className={cn('h-4 w-4 shrink-0', r.status === 'error' ? 'text-crit' : 'text-warn')} />}
                <span className="text-fg">{r.status}</span><span className="text-muted">{r.trigger}</span>
                <span className="num ms-auto text-muted">{r.duration_ms !== null ? `${r.duration_ms} ms, ` : ''}{dateTime(r.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}

function LogRun({ w, open, onClose }: { w: Workflow; open: boolean; onClose: () => void }) {
  const { t } = useI18n()
  const { busy, run } = useAction()
  const [status, setStatus] = useState('success')
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent closeLabel={t('common.close')}>
        <DialogTitle>{t('auto.logRun')}: {w.id}</DialogTitle>
        <DialogDescription>{t('auto.logRunHint')}</DialogDescription>
        <div className="mt-4 space-y-3">
          <Select value={status} onValueChange={setStatus} options={[{ value: 'success', label: 'success' }, { value: 'error', label: 'error' }, { value: 'skipped', label: 'skipped' }]} />
          <Button variant="primary" loading={busy === 'log'} onClick={async () => { if (await run('log', () => api.post('/automation/runs', { workflow: w.id, status, trigger: 'manual', details: { logged_from: 'ui' } }), t('auto.logged'))) onClose() }}>{t('auto.logRun')}</Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function LiveFeed({ runs }: { runs: AutomationOverview['recent_runs'] }) {
  const { t, lang } = useI18n()
  const seen = useRef<Set<number> | null>(null)
  const [fresh, setFresh] = useState<Set<number>>(new Set())
  const [hide, setHide] = useState(true)
  const shown = hide ? runs.filter((r) => r.trigger !== 'error-branch') : runs
  useEffect(() => {
    const ids = new Set(runs.map((r) => r.run_id))
    if (seen.current) {
      const added = runs.filter((r) => !seen.current!.has(r.run_id)).map((r) => r.run_id)
      if (added.length) { setFresh(new Set(added)); window.setTimeout(() => setFresh(new Set()), 6000) }
    }
    seen.current = ids
  }, [runs])
  return (
    <Card title={t('auto.feed')} subtitle={t('auto.feedSub')} action={<label className="flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={hide} onChange={(e) => setHide(e.target.checked)} className="accent-[rgb(var(--primary))]" />{t('auto.hideTest')}</label>}>
      {shown.length === 0 ? <Empty title={t('auto.noRuns')} hint={t('auto.noRunsHint')} /> : (
        <ul className="max-h-[27rem] space-y-1.5 overflow-auto pe-1">
          <AnimatePresence initial={false}>
            {shown.slice(0, 30).map((r) => {
              const doc = docOf(r.workflow)
              return (
                <motion.li key={r.run_id} layout initial={{ opacity: 0, x: lang === 'ar' ? 16 : -16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
                  className={`flex items-center gap-3 rounded-xl border px-3 py-2 text-xs ${fresh.has(r.run_id) ? (r.status === 'error' ? 'border-crit/60 bg-crit/10' : 'border-ok/50 bg-ok/10') : 'border-line/70 bg-surface/30'}`}>
                  {r.status === 'success' ? <CheckCircle2 className="h-4 w-4 shrink-0 text-ok" /> : <XCircle className={`h-4 w-4 shrink-0 ${r.status === 'error' ? 'text-crit' : 'text-warn'}`} />}
                  {doc ? <Link to={`/app/automation/${r.workflow}`} className="font-mono text-[11.5px] text-primary hover:underline" dir="ltr">{r.workflow}</Link> : <span className="font-mono text-[11.5px]">{r.workflow}</span>}
                  <span className="min-w-0 truncate text-slate-300">{doc ? bi(doc.title, lang) : r.trigger}</span>
                  {fresh.has(r.run_id) && <Badge tone={r.status === 'error' ? 'red' : 'green'}>{t('auto.new')}</Badge>}
                  <span className="num ms-auto shrink-0 text-muted">{r.duration_ms !== null ? `${r.duration_ms} ms, ` : ''}{dateTime(r.created_at)}</span>
                </motion.li>
              )
            })}
          </AnimatePresence>
        </ul>
      )}
    </Card>
  )
}

function N8n({ api: n }: { api: N8nApi | null }) {
  const { t } = useI18n()
  return (
    <Card title={<span className="flex items-center gap-2"><PlugZap className="h-4 w-4 text-cyan" />{t('auto.n8n')}</span>} subtitle={t('auto.n8nSub')}>
      {n === null ? (
        <div className="flex items-start gap-3 rounded-xl border border-line bg-surface/50 p-4 text-sm text-slate-300">
          <Link2Off className="mt-0.5 h-4 w-4 shrink-0 text-muted" />
          <div><div className="font-medium text-fg">{t('auto.n8nConnect')}</div><p className="mt-1 text-muted">{t('auto.n8nHint')} <code className="rounded bg-surface px-1 font-mono text-xs">N8N_API_URL</code> / <code className="rounded bg-surface px-1 font-mono text-xs">N8N_API_KEY</code></p></div>
        </div>
      ) : n.error ? <ErrorBanner message={n.error} /> : (
        <div className="grid gap-4 xl:grid-cols-2">
          <div>
            <h4 className="label">{t('auto.n8nWorkflows')}</h4>
            {n.workflows?.length ? (
              <ul className="divide-y divide-line/60 rounded-xl border border-line">
                {n.workflows.map((w) => (
                  <li key={w.id} className="flex items-center justify-between gap-2 px-3 py-2 text-sm"><span className="truncate">{w.name}</span><Badge tone={w.active ? 'green' : 'slate'}>{w.active ? t('auto.active') : t('auto.inactive')}</Badge></li>
                ))}
              </ul>
            ) : <Empty title={t('common.noData')} />}
          </div>
          <div>
            <h4 className="label">{t('auto.n8nExecutions')}</h4>
            {n.executions?.length ? (
              <Table maxHeight="max-h-72">
                <thead><tr><th className="th">{t('auto.workflow')}</th><th className="th">{t('audit.status')}</th><th className="th">{t('auto.started')}</th></tr></thead>
                <tbody className="divide-y divide-line/60">
                  {n.executions.slice(0, 50).map((e) => (
                    <tr key={e.id}><td className="td max-w-[14rem] truncate">{e.workflow}</td><td className="td"><Badge tone={runTone(e.status)}>{e.status}</Badge></td><td className="td num text-muted">{dateTime(e.started_at)}</td></tr>
                  ))}
                </tbody>
              </Table>
            ) : <Empty title={t('common.noData')} />}
          </div>
        </div>
      )}
    </Card>
  )
}
