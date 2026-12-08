import { useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from 'recharts'
import { Activity, FlaskConical, Play, ShieldCheck, Sparkles, TrendingDown, TrendingUp } from 'lucide-react'
import { api, ApiError } from '../api'
import { axisProps, C, ChartBox, LegendDots, tip } from '../components/charts'
import { Badge, Card, CardSkeleton, Drawer, Empty, ErrorBanner, PageHeader, Select, Skeleton, Spinner, Table, useFriendly, type Tone } from '../components/legacy'
import { useAuth, useI18n } from '../context'
import { dateShort, dateTime, monthLabel, num, pct, plainPct, ratioPct } from '../format'
import { useApi } from '../hooks'
import type { Anomaly, AnomalyList, AnomalyRunResult, AnomalySummary, DetectorMetrics, DriverRow, ExplainResponse, Severity } from '../types'

const SEV: Severity[] = ['critical', 'high', 'medium', 'low']
const SEV_TONE: Record<Severity, Tone> = { critical: 'red', high: 'amber', medium: 'blue', low: 'slate' }
const SEV_COLOR: Record<Severity, string> = { critical: C.rose, high: C.amber, medium: C.blue, low: C.slate }
const DRIVER_KEYS = ['country', 'product_family', 'product', 'customer'] as const

export default function Anomalies() {
  const { t, td } = useI18n()
  const { isAdmin } = useAuth()
  const [days, setDays] = useState('365')
  const [metric, setMetric] = useState('')
  const [scope, setScope] = useState('')
  const [severity, setSeverity] = useState('')
  const [includeTest, setIncludeTest] = useState(false)
  const [selected, setSelected] = useState<Anomaly | null>(null)
  const summary = useApi(() => api.get<AnomalySummary>('/anomalies/summary'), [])
  const list = useApi(() => api.get<AnomalyList>('/anomalies', { days: days === 'all' ? 1000 : days, metric, severity, include_test: includeTest, limit: 500 }), [days, metric, severity, includeTest])

  const metrics = useMemo(() => [...new Set(summary.data?.by_type.map((x) => x.metric) ?? [])], [summary.data])
  const scopes = useMemo(() => [...new Set(list.data?.items.map((x) => x.scope) ?? [])].sort(), [list.data])
  const items = useMemo(() => (list.data?.items ?? []).filter((a) => !scope || a.scope === scope), [list.data, scope])
  const refresh = () => { summary.reload(); list.reload() }

  return (
    <>
      <PageHeader title={t('anom.title')} subtitle={t('anom.subtitle')} actions={isAdmin ? <RunDetector onDone={(test) => { if (test) setIncludeTest(true); refresh() }} /> : undefined} />
      {(summary.error || list.error) && <div className="mb-4"><ErrorBanner message={(summary.error ?? list.error)!} onRetry={refresh} /></div>}

      <div className="mb-4 grid grid-cols-2 gap-4 md:grid-cols-4">
        {SEV.map((s) => {
          const n = summary.data?.by_severity[s] ?? 0
          const active = severity === s
          return (
            <button key={s} onClick={() => setSeverity(active ? '' : s)} className={`glass p-4 text-start transition hover:bg-surface/60 ${active ? 'ring-2 ring-fg/30' : ''}`} aria-pressed={active}>
              <div className="flex items-center gap-2 text-xs font-medium text-slate-400">
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: SEV_COLOR[s] }} /> {td('sev', s)}
              </div>
              {summary.loading && !summary.data ? <Skeleton className="mt-3 h-8 w-16" /> : <div className="num mt-2 text-3xl font-semibold text-fg">{num(n)}</div>}
              <div className="mt-1 text-xs text-muted">{t('anom.incidents')}</div>
            </button>
          )
        })}
      </div>

      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={t('anom.timeline')} subtitle={t('anom.timelineSub')}
          action={<LegendDots items={[{ label: t('anom.allIncidents'), color: C.blue }, { label: t('anom.highCritical'), color: C.rose }]} />}>
          {summary.loading && !summary.data ? <Skeleton className="h-64" /> : summary.data && summary.data.timeline.length ? (
            <ChartBox height={260}>
              <BarChart data={summary.data.timeline.map((x) => ({ ...x, other: x.n - (x.high ?? 0), high: x.high ?? 0 }))} margin={{ left: 0, right: 8, top: 8 }}>
                <CartesianGrid stroke={C.grid} vertical={false} />
                <XAxis dataKey="month" tickFormatter={monthLabel} {...axisProps} />
                <YAxis allowDecimals={false} {...axisProps} width={32} />
                {tip((v) => num(v), monthLabel)}
                <Bar dataKey="high" name={t('anom.highCritical')} stackId="a" fill={C.rose} />
                <Bar dataKey="other" name={t('anom.otherIncidents')} stackId="a" fill={C.blue} radius={[6, 6, 0, 0]} />
              </BarChart>
            </ChartBox>
          ) : <Empty title={t('common.noData')} />}
        </Card>
        <Card title={t('anom.byType')}>
          {summary.data ? (
            <ul className="space-y-2">
              {summary.data.by_type.map((x) => (
                <li key={`${x.metric}-${x.direction}`} className="flex items-center gap-2 text-sm">
                  {x.direction === 'spike' ? <TrendingUp className="h-4 w-4 text-amber-400" /> : <TrendingDown className="h-4 w-4 text-rose-400" />}
                  <span className="text-slate-200">{td('metric', x.metric)}</span>
                  <span className="text-xs text-muted">{td('dir', x.direction)}</span>
                  <span className="num ms-auto font-semibold text-fg">{x.n}</span>
                </li>
              ))}
            </ul>
          ) : <Skeleton className="h-40" />}
        </Card>
      </div>

      <Card title={t('anom.incidentsTitle')} subtitle={list.data ? t('anom.asOf', { date: dateShort(list.data.as_of) }) : undefined}>
        <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Select label={t('anom.window')} value={days} onChange={setDays}>
            {['7', '30', '90', '365'].map((d) => <option key={d} value={d}>{t('anom.lastDays', { n: d })}</option>)}
            <option value="all">{t('anom.allTime')}</option>
          </Select>
          <Select label={t('anom.metric')} value={metric} onChange={setMetric}>
            <option value="">{t('common.all')}</option>
            {metrics.map((m) => <option key={m} value={m}>{td('metric', m)}</option>)}
          </Select>
          <Select label={t('anom.scope')} value={scope} onChange={setScope}>
            <option value="">{t('common.all')}</option>
            {scopes.map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
          <Select label={t('anom.severity')} value={severity} onChange={setSeverity}>
            <option value="">{t('common.all')}</option>
            {SEV.map((s) => <option key={s} value={s}>{td('sev', s)}</option>)}
          </Select>
          <label className="flex items-end gap-2 pb-2 text-sm text-slate-300">
            <input type="checkbox" className="h-4 w-4 accent-brand-purple" checked={includeTest} onChange={(e) => setIncludeTest(e.target.checked)} />
            {t('anom.includeTest')}
          </label>
        </div>
        {list.loading && !list.data ? <div className="space-y-2">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-10" />)}</div>
          : items.length === 0 ? <Empty title={t('anom.empty')} hint={t('anom.emptyHint')} icon={<ShieldCheck className="h-8 w-8" />} /> : (
            <Table maxHeight="max-h-[560px]">
              <thead className="sticky top-0 z-10 bg-card backdrop-blur">
                <tr>
                  <th className="th">{t('common.date')}</th><th className="th">{t('anom.metric')}</th><th className="th">{t('anom.scope')}</th>
                  <th className="th text-end">{t('anom.observed')}</th><th className="th text-end">{t('anom.expected')}</th>
                  <th className="th text-end">{t('anom.deviation')}</th><th className="th text-end">{t('anom.z')}</th><th className="th">{t('anom.severity')}</th><th className="th">{t('anom.event')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {items.map((a) => (
                  <tr key={a.alert_id} onClick={() => setSelected(a)} className="cursor-pointer hover:bg-surface/50" tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && setSelected(a)}>
                    <td className="td num whitespace-nowrap">{dateShort(a.alert_date)}</td>
                    <td className="td"><span className="inline-flex items-center gap-1.5">{a.direction === 'spike' ? <TrendingUp className="h-3.5 w-3.5 text-amber-400" /> : <TrendingDown className="h-3.5 w-3.5 text-rose-400" />}{td('metric', a.metric)}{a.source === 'test' && <Badge tone="purple"><FlaskConical className="h-3 w-3" />{t('anom.test')}</Badge>}</span></td>
                    <td className="td text-slate-400">{a.scope}</td>
                    <td className="td num text-end">{num(a.observed, 1)}</td>
                    <td className="td num text-end text-slate-400">{num(a.expected, 1)}</td>
                    <td className={`td num text-end font-semibold ${a.deviation_pct < 0 ? 'text-rose-400' : 'text-emerald-400'}`}>{pct(a.deviation_pct)}</td>
                    <td className="td num text-end">{a.robust_z.toFixed(1)}</td>
                    <td className="td"><Badge tone={SEV_TONE[a.severity]}>{td('sev', a.severity)}</Badge></td>
                    <td className="td max-w-[12rem] truncate text-slate-400">{a.known_event ?? '-'}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      </Card>

      <div className="mt-4">
        {summary.loading && !summary.data ? <CardSkeleton height="h-40" /> : summary.data?.detector_benchmark && <Benchmark b={summary.data.detector_benchmark} />}
      </div>

      <Drawer open={!!selected} onClose={() => setSelected(null)} title={selected ? `${td('metric', selected.metric)}, ${selected.scope}` : ''} width="max-w-2xl">
        {selected && <Detail a={selected} />}
      </Drawer>
    </>
  )
}

function RunDetector({ onDone }: { onDone: (test: boolean) => void }) {
  const { t } = useI18n()
  const friendly = useFriendly()
  const [scenario, setScenario] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const run = async () => {
    setBusy(true); setMsg(null)
    try {
      const r = await api.post<AnomalyRunResult>('/anomalies/run', scenario ? { test_scenario: scenario, reset_test: true } : {})
      setMsg({ ok: true, text: t('anom.runResult', { date: r.date, detected: r.detected ?? 0, inserted: r.inserted ?? 0 }) })
      onDone(!!r.test_data)
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : 'SERVER' })
    } finally { setBusy(false) }
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select className="input !w-auto" value={scenario} onChange={(e) => setScenario(e.target.value)} aria-label={t('anom.scenario')}>
        <option value="">{t('anom.scenarioNone')}</option>
        <option value="drop">{t('anom.scenarioDrop')}</option>
        <option value="spike">{t('anom.scenarioSpike')}</option>
      </select>
      <button className="btn-primary" onClick={run} disabled={busy}>{busy ? <Spinner /> : <Play className="h-4 w-4" />} {t('anom.run')}</button>
      {msg && <span className={`text-xs ${msg.ok ? 'text-emerald-300' : 'text-rose-300'}`} role="status">{msg.ok ? msg.text : friendly(msg.text)}</span>}
    </div>
  )
}

function Detail({ a }: { a: Anomaly }) {
  const { t, td } = useI18n()
  const [explanation, setExplanation] = useState(a.explanation)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const explain = async (force: boolean) => {
    setBusy(true); setErr(null)
    try {
      const r = await api.post<ExplainResponse>(`/anomalies/${a.alert_id}/explain`, {}, force ? { force: true } : undefined)
      setExplanation(r.explanation)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const drivers = a.drivers ?? {}
  const note = typeof drivers.note === 'string' ? drivers.note : null

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={SEV_TONE[a.severity]}>{td('sev', a.severity)}</Badge>
        <Badge tone={a.direction === 'spike' ? 'amber' : 'red'}>{td('dir', a.direction)}</Badge>
        <Badge><span className="num">{dateShort(a.alert_date)}</span></Badge>
        {a.source === 'test' && <Badge tone="purple"><FlaskConical className="h-3 w-3" /> {t('anom.test')}</Badge>}
        {a.known_event && <Badge tone="cyan">{a.known_event}</Badge>}
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { l: t('anom.observed'), v: num(a.observed, 1), c: 'text-fg' },
          { l: t('anom.expected'), v: num(a.expected, 1), c: 'text-slate-300' },
          { l: t('anom.deviation'), v: pct(a.deviation_pct), c: a.deviation_pct < 0 ? 'text-rose-400' : 'text-emerald-400' },
          { l: t('anom.z'), v: a.robust_z.toFixed(2), c: 'text-fg' },
        ].map((m) => (
          <div key={m.l} className="rounded-xl border border-line bg-surface/50 p-3">
            <div className="text-[11px] text-slate-400">{m.l}</div>
            <div className={`num mt-1 text-lg font-semibold ${m.c}`}>{m.v}</div>
          </div>
        ))}
      </div>
      <div className="text-xs text-muted">{t('anom.score')}: <span className="num">{a.anomaly_score.toFixed(3)}</span>, {t('anom.scope')}: {a.scope}, {t('anom.detectedAt')}: <span className="num">{dateTime(a.created_at)}</span></div>

      {a.facts && <section><h4 className="label">{t('anom.facts')}</h4><p className="rounded-xl bg-surface/50 p-3 text-sm leading-relaxed text-slate-300">{a.facts}</p></section>}

      <section>
        <h4 className="label">{t('anom.drivers')}</h4>
        {note && <p className="rounded-xl bg-surface/50 p-3 text-sm text-slate-400">{note}</p>}
        {!note && DRIVER_KEYS.every((k) => !Array.isArray(drivers[k]) || (drivers[k] as DriverRow[]).length === 0) && <p className="text-sm text-muted">{t('anom.noDrivers')}</p>}
        <div className="space-y-3">
          {DRIVER_KEYS.map((k) => {
            const rows = drivers[k]
            if (!Array.isArray(rows) || rows.length === 0) return null
            return (
              <div key={k}>
                <div className="mb-1 text-xs font-medium text-slate-400">{td('driver', k)}</div>
                <Table>
                  <thead><tr><th className="th">{t('anom.segment')}</th><th className="th text-end">{t('anom.actual')}</th><th className="th text-end">{t('anom.expected')}</th><th className="th text-end">{t('anom.change')}</th><th className="th text-end">{t('anom.share')}</th></tr></thead>
                  <tbody className="divide-y divide-line/60">
                    {rows.map((r) => (
                      <tr key={r.segment}>
                        <td className="td max-w-[14rem] truncate" title={r.segment}>{r.segment}</td>
                        <td className="td num text-end">{num(r.actual, 1)}</td>
                        <td className="td num text-end text-slate-400">{num(r.expected, 1)}</td>
                        <td className={`td num text-end ${r.change < 0 ? 'text-rose-400' : 'text-emerald-400'}`}>{r.change > 0 ? '+' : ''}{num(r.change, 1)}</td>
                        <td className="td num text-end">{plainPct(r.share_of_change_pct, 0)}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
            )
          })}
        </div>
      </section>

      <section>
        <div className="mb-2 flex items-center justify-between gap-2">
          <h4 className="label !mb-0">{t('anom.explanation')}</h4>
          <button className="btn-primary !py-1.5" onClick={() => explain(!!explanation)} disabled={busy}>
            {busy ? <Spinner /> : <Sparkles className="h-4 w-4" />} {explanation ? t('anom.reExplain') : t('anom.explain')}
          </button>
        </div>
        {err && <ErrorBanner message={err} />}
        {explanation ? <p className="rounded-xl border border-brand-purple/30 bg-brand-purple/10 p-3 text-sm leading-relaxed text-slate-200">{explanation}</p>
          : !err && <p className="flex items-center gap-2 text-sm text-muted"><Activity className="h-4 w-4" /> {t('anom.noExplanation')}</p>}
      </section>
    </div>
  )
}

function Benchmark({ b }: { b: NonNullable<AnomalySummary['detector_benchmark']> }) {
  const { t } = useI18n()
  const rows: { name: string; tone: Tone; m: DetectorMetrics }[] = [
    { name: t('anom.bm.ours'), tone: 'purple', m: b.ours },
    { name: t('anom.bm.plan'), tone: 'amber', m: b.plan_rule_7day_avg_20pct },
    { name: t('anom.bm.planEqual', { n: b.plan_rule_at_equal_false_alert_budget.threshold_pct ?? '' }), tone: 'blue', m: b.plan_rule_at_equal_false_alert_budget },
  ]
  const factorData = Object.keys(b.ours.recall_by_factor)
    .sort((x, y) => parseFloat(x.slice(1)) - parseFloat(y.slice(1)))
    .map((f) => ({ factor: f, ours: b.ours.recall_by_factor[f], plan: b.plan_rule_7day_avg_20pct.recall_by_factor[f], equal: b.plan_rule_at_equal_false_alert_budget.recall_by_factor[f] }))
  return (
    <Card title={t('anom.bm.title')} subtitle={t('anom.bm.subtitle', { runs: b.runs, n: b.injected_anomalies })}>
      <Table>
        <thead><tr><th className="th">{t('anom.bm.detector')}</th><th className="th text-end">{t('anom.bm.recall')}</th><th className="th text-end">{t('anom.bm.precision')}</th><th className="th text-end">{t('anom.bm.falseAlerts')}</th></tr></thead>
        <tbody className="divide-y divide-line/60">
          {rows.map((r) => (
            <tr key={r.name}>
              <td className="td"><Badge tone={r.tone}>{r.name}</Badge></td>
              <td className="td num text-end">{ratioPct(r.m.recall, 1)}</td>
              <td className="td num text-end">{ratioPct(r.m.precision, 1)}</td>
              <td className="td num text-end">{r.m.false_alerts_per_100_trading_days.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </Table>
      <h4 className="label mt-5">{t('anom.bm.byFactor')}</h4>
      <ChartBox height={220}>
        <BarChart data={factorData} margin={{ left: 0, right: 8, top: 8 }}>
          <CartesianGrid stroke={C.grid} vertical={false} />
          <XAxis dataKey="factor" {...axisProps} />
          <YAxis tickFormatter={(v: number) => `${Math.round(v * 100)}%`} domain={[0, 1]} {...axisProps} width={42} />
          {tip((v) => ratioPct(v, 1))}
          <Bar dataKey="ours" name={rows[0].name} fill={C.purple} radius={[4, 4, 0, 0]} />
          <Bar dataKey="plan" name={rows[1].name} fill={C.amber} radius={[4, 4, 0, 0]} />
          <Bar dataKey="equal" name={rows[2].name} fill={C.blue} radius={[4, 4, 0, 0]} />
        </BarChart>
      </ChartBox>
      <p className="mt-3 text-xs leading-relaxed text-slate-400">{t('anom.bm.note')}</p>
    </Card>
  )
}
