import { useEffect, useRef, useState } from 'react'
import { Area, CartesianGrid, ComposedChart, Line, LineChart, ReferenceLine, XAxis, YAxis } from 'recharts'
import { Brain, CheckCircle2, RefreshCw, TrendingUp } from 'lucide-react'
import { api, ApiError } from '../api'
import { axisProps, BarList, C, ChartBox, LegendDots, tip } from '../components/charts'
import { Badge, Card, CardSkeleton, Empty, ErrorBanner, PageHeader, Skeleton, Spinner, Table, Tabs, useFriendly } from '../components/legacy'
import { useAuth, useI18n } from '../context'
import { compact, dateShort, dateTime, gbp, gbpCompact, num, plainPct, shortDay } from '../format'
import { useApi } from '../hooks'
import type { Key } from '../i18n'
import { ReferenceArea } from 'recharts'
import type { ChurnMetrics, ExplainModelResponse, ForecastModelInfo, ForecastResponse, ModelsResponse, RetrainStatus } from '../types'

interface HBack { n_origins: number; sufficient: boolean; note?: string | null; wape_pct: Record<string, number>; mae: Record<string, number>; total_abs_pct_error: Record<string, number> }
type FcRes = ForecastResponse & { history?: { date: string; actual: number }[]; trained_horizon_days?: number; extrapolated_days?: number; horizon_backtest?: HBack }
const HORIZONS = [7, 30, 90]

export default function Predictions() {
  const { t } = useI18n()
  const { isAdmin } = useAuth()
  const [target, setTarget] = useState<'revenue' | 'units'>('revenue')
  const [horizon, setHorizon] = useState(30)
  const models = useApi(() => api.get<ModelsResponse>('/ml/models'), [])
  const fc = useApi(() => api.post<FcRes>('/predict/forecast', { target, horizon }), [target, horizon])

  return (
    <>
      <PageHeader title={t('pred.title')} subtitle={t('pred.subtitle')} actions={isAdmin ? <Retrain onDone={() => { models.reload(); fc.reload() }} /> : undefined} />
      <ForecastSection fc={fc} target={target} setTarget={setTarget} horizon={horizon} setHorizon={setHorizon} />
      <div className="mt-6">
        {models.error && <ErrorBanner message={models.error} onRetry={models.reload} />}
        {models.loading && !models.data && <div className="grid gap-4 lg:grid-cols-2"><CardSkeleton /><CardSkeleton /></div>}
        {models.data && <ModelSection m={models.data} target={target} />}
      </div>
      <div className="mt-4"><Versions /></div>
      <div className="mt-4"><ShapSection /></div>
    </>
  )
}

function ForecastSection({ fc, target, setTarget, horizon, setHorizon }: {
  fc: ReturnType<typeof useApi<FcRes>>
  target: 'revenue' | 'units'; setTarget: (v: 'revenue' | 'units') => void; horizon: number; setHorizon: (v: number) => void
}) {
  const { t } = useI18n()
  const d = fc.data
  const money = target === 'revenue'
  const fmt = (v: number) => (money ? gbp(v) : num(v))
  const axisFmt = (v: number) => (money ? gbpCompact(v) : compact(v))
  const hist = (d?.history ?? []).map((h) => ({ date: h.date, actual: h.actual }))
  const chartData = [...hist, ...(d?.daily.map((x) => ({ date: x.date, predicted: x.predicted, band: [x.lower, x.upper] as [number, number] })) ?? [])]
  const extra = d?.extrapolated_days ?? 0
  const exStart = extra > 0 && d ? d.daily[d.daily.length - extra]?.date : undefined
  const exEnd = d?.daily[d.daily.length - 1]?.date

  return (
    <Card
      title={t('pred.forecast')}
      subtitle={d ? t('pred.origin', { date: dateShort(d.origin) }) : undefined}
      action={
        <div className="flex flex-wrap items-center gap-2">
          <Tabs value={target} onChange={setTarget} items={[{ id: 'revenue', label: t('pred.revenue') }, { id: 'units', label: t('pred.units') }]} />
          <Tabs value={String(horizon)} onChange={(v) => setHorizon(Number(v))} items={HORIZONS.map((h) => ({ id: String(h), label: t('pred.days', { n: h }) }))} />
        </div>
      }
    >
      {fc.error && <ErrorBanner message={fc.error} onRetry={fc.reload} />}
      {fc.loading && !d && <Skeleton className="h-80" />}
      {d && (
        <div className={fc.loading ? 'opacity-60 transition-opacity' : ''}>
          <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label={t('pred.totalPredicted')} value={fmt(d.total_predicted)} accent />
            <Stat label={t('pred.interval80')} value={`${fmt(d.total_lower)} - ${fmt(d.total_upper)}`} small />
            <Stat label={t('pred.horizon')} value={t('pred.days', { n: d.horizon_days })} />
            <Stat label={t('pred.modelVersion')} value={d.model_version} small />
          </div>
          <LegendDots items={[{ label: t('pred.actual'), color: C.cyan }, { label: t('pred.predicted'), color: C.purple }, { label: t('pred.band'), color: 'rgb(var(--purple) / 0.5)' }]} />
          <ChartBox height={320}>
            <ComposedChart data={chartData} margin={{ left: 0, right: 8, top: 12 }}>
              <defs>
                <linearGradient id="band" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={C.purple} stopOpacity={0.35} /><stop offset="1" stopColor={C.purple} stopOpacity={0.08} /></linearGradient>
              </defs>
              <CartesianGrid stroke={C.grid} vertical={false} />
              <XAxis dataKey="date" tickFormatter={shortDay} {...axisProps} minTickGap={24} />
              <YAxis tickFormatter={axisFmt} {...axisProps} width={56} />
              {tip((v) => fmt(v), shortDay)}
              {exStart && exEnd && <ReferenceArea x1={exStart} x2={exEnd} fill={C.amber} fillOpacity={0.07} label={{ value: t('pred.extrapolated', { n: extra }), fill: C.amber, fontSize: 11, position: 'insideTop' }} />}
              <Area dataKey="band" name={t('pred.band')} stroke="none" fill="url(#band)" isAnimationActive={false} />
              <Line type="monotone" dataKey="actual" name={t('pred.actual')} stroke={C.cyan} strokeWidth={2} dot={false} isAnimationActive={false} />
              <Line type="monotone" dataKey="predicted" name={t('pred.predicted')} stroke={C.purple} strokeWidth={2.5} strokeDasharray="6 4" dot={{ r: 2.5, fill: C.purple }} />
            </ComposedChart>
          </ChartBox>
          {extra > 0 && <p className="mt-2 rounded-lg border border-warn/30 bg-warn/10 px-3 py-2 text-xs text-amber-200">{t('pred.extraNote', { n: extra, h: d.trained_horizon_days ?? 56 })}</p>}
          {d.horizon_backtest && (
            <div className="mt-3 rounded-xl border border-line bg-surface/30 p-3 text-xs">
              <div className="label">{t('pred.hbTitle', { n: d.horizon_days })}</div>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <div><div className="text-muted">{t('pred.origins')}</div><div className="num text-sm font-semibold text-fg">{d.horizon_backtest.n_origins}</div></div>
                <div><div className="text-muted">WAPE xgboost</div><div className="num text-sm font-semibold text-fg">{plainPct(d.horizon_backtest.wape_pct.xgboost)}</div></div>
                <div><div className="text-muted">{t('pred.bestBaseline')}</div><div className="num text-sm font-semibold text-fg">{plainPct(Math.min(...Object.entries(d.horizon_backtest.wape_pct).filter(([k]) => k !== 'xgboost').map(([, v]) => v)))}</div></div>
                <div><div className="text-muted">MAE</div><div className="num text-sm font-semibold text-fg">{money ? gbp(d.horizon_backtest.mae.xgboost) : num(d.horizon_backtest.mae.xgboost)}</div></div>
              </div>
              {!d.horizon_backtest.sufficient && <p className="mt-2 text-amber-300">{t('pred.insufficient')} {d.horizon_backtest.note}</p>}
            </div>
          )}
          <p className="mt-2 text-xs text-muted">{d.note}</p>
        </div>
      )}
    </Card>
  )
}

const Stat = ({ label, value, accent, small }: { label: string; value: string; accent?: boolean; small?: boolean }) => (
  <div className="rounded-xl border border-line bg-surface/50 p-3">
    <div className="text-[11px] text-slate-400">{label}</div>
    <div className={`num mt-1 font-semibold ${small ? 'text-sm' : 'text-xl'} ${accent ? 'text-gradient' : 'text-fg'}`}>{value}</div>
  </div>
)

function ModelSection({ m, target }: { m: ModelsResponse; target: 'revenue' | 'units' }) {
  const info = target === 'revenue' ? m.forecast_revenue : m.forecast_units
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <ForecastModel info={info} target={target} />
      <ChurnModel m={m} />
    </div>
  )
}

function ForecastModel({ info, target }: { info: ForecastModelInfo; target: 'revenue' | 'units' }) {
  const { t, td } = useI18n()
  const e = info.evaluation
  const wape = Object.entries(e.wape_pct).map(([k, v]) => ({ label: td('model', k), value: v, color: k === 'xgboost' ? C.purple : C.slate }))
  const total = Object.entries(e.total_30d_abs_pct_error).map(([k, v]) => ({ label: td('model', k), value: v, color: k === 'xgboost' ? C.purple : C.slate }))
  const money = target === 'revenue'
  return (
    <Card title={<span className="flex items-center gap-2"><TrendingUp className="h-4 w-4 text-brand-blue" /> {t('pred.forecastModel', { target: t(target === 'revenue' ? 'pred.revenue' : 'pred.units') })}</span>}
      subtitle={t('pred.trainedThrough', { date: dateShort(info.trained_through), rows: num(info.train_rows) })}
      action={<Badge tone="purple">v<span className="num">{info.version}</span></Badge>}>
      <h4 className="label">{t('pred.wape')}</h4>
      <BarList items={wape} format={(v) => plainPct(v)} />
      <p className="mt-1 text-xs text-muted">{t('pred.wapeHint', { n: e.test_pairs })}</p>
      <h4 className="label mt-5">{t('pred.total30')}</h4>
      <BarList items={total} format={(v) => plainPct(v)} />
      <h4 className="label mt-5">{t('pred.backtest')}</h4>
      <LegendDots items={[{ label: t('pred.actual'), color: C.cyan }, { label: t('pred.predicted'), color: C.purple }]} />
      <ChartBox height={200}>
        <LineChart data={e.backtest_series} margin={{ left: 0, right: 8, top: 8 }}>
          <CartesianGrid stroke={C.grid} vertical={false} />
          <XAxis dataKey="date" tickFormatter={shortDay} {...axisProps} minTickGap={28} />
          <YAxis tickFormatter={money ? gbpCompact : compact} {...axisProps} width={52} />
          {tip((v) => (money ? gbp(v) : num(v)), shortDay)}
          <Line type="monotone" dataKey="actual" name={t('pred.actual')} stroke={C.cyan} strokeWidth={2} dot={false} />
          <Line type="monotone" dataKey="predicted" name={t('pred.predicted')} stroke={C.purple} strokeWidth={2} strokeDasharray="5 3" dot={false} />
        </LineChart>
      </ChartBox>
    </Card>
  )
}

const METRICS: { key: 'roc_auc' | 'pr_auc' | 'brier'; lowerBetter?: boolean }[] = [{ key: 'roc_auc' }, { key: 'pr_auc' }, { key: 'brier', lowerBetter: true }]

function ChurnModel({ m }: { m: ModelsResponse }) {
  const { t, td } = useI18n()
  const c = m.churn
  const ev = c.evaluation
  const entries = Object.entries(ev.test) as [string, ChurnMetrics][]
  return (
    <Card title={<span className="flex items-center gap-2"><Brain className="h-4 w-4 text-brand-purple" /> {t('pred.churnModel')}</span>}
      subtitle={t('pred.churnDef', { def: ev.definition })} action={<Badge tone="purple">v<span className="num">{c.version}</span></Badge>}>
      <div className="space-y-4">
        {METRICS.map(({ key, lowerBetter }) => {
          const rows = entries.filter(([, v]) => typeof v[key] === 'number').map(([k, v]) => ({ label: td('model', k), value: v[key] as number, color: k === 'xgboost' ? C.purple : C.slate }))
          return (
            <div key={key}>
              <h4 className="label">{t(`pred.metric.${key}` as Key)} <span className="normal-case text-muted">({lowerBetter ? t('pred.lowerBetter') : t('pred.higherBetter')})</span></h4>
              <BarList items={rows} format={(v) => v.toFixed(3)} />
            </div>
          )
        })}
      </div>
      <h4 className="label mt-5">{t('pred.calibration')}</h4>
      <p className="mb-1 text-xs text-muted">{t('pred.calibrationHint')}</p>
      {ev.calibration?.length ? (
        <ChartBox height={220}>
          <LineChart data={ev.calibration} margin={{ left: 0, right: 12, top: 8 }}>
            <CartesianGrid stroke={C.grid} />
            <XAxis type="number" dataKey="mean_predicted" domain={[0, 1]} tickFormatter={(v: number) => v.toFixed(1)} {...axisProps} />
            <YAxis type="number" domain={[0, 1]} tickFormatter={(v: number) => v.toFixed(1)} {...axisProps} width={34} />
            <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke={C.slate} strokeDasharray="4 4" />
            {tip((v) => v.toFixed(3))}
            <Line type="monotone" dataKey="observed_rate" name={t('pred.observed')} stroke={C.cyan} strokeWidth={2} dot={{ r: 3, fill: C.cyan }} />
          </LineChart>
        </ChartBox>
      ) : <Empty title={t('common.noData')} />}
      <p className="mt-2 text-xs text-muted">{t('pred.churnTest', { rate: (ev.test_churn_rate * 100).toFixed(1), rows: num(c.train_rows) })}</p>
    </Card>
  )
}

function ShapSection() {
  const { t } = useI18n()
  const [model, setModel] = useState<'forecast' | 'churn'>('forecast')
  const { data, loading, error, reload } = useApi(() => api.post<ExplainModelResponse>('/explain', { model }), [model])
  const items = (data?.global_importance ?? []).slice(0, 15).map((x) => ({ label: x.label, value: x.mean_abs_shap, color: model === 'churn' ? C.purple : C.blue }))
  return (
    <Card title={t('pred.shap')} subtitle={t('pred.shapHint')}
      action={<Tabs value={model} onChange={setModel} items={[{ id: 'forecast', label: t('pred.forecastTab') }, { id: 'churn', label: t('pred.churnTab') }]} />}>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data ? <Skeleton className="h-64" /> : items.length ? <BarList items={items} format={(v) => v.toFixed(3)} /> : !error && <Empty title={t('common.noData')} />}
      {data?.note && <p className="mt-3 text-xs text-muted">{data.note}</p>}
    </Card>
  )
}

function Retrain({ onDone }: { onDone: () => void }) {
  const { t } = useI18n()
  const friendly = useFriendly()
  const [status, setStatus] = useState<RetrainStatus | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const timer = useRef<number | undefined>(undefined)
  const wasRunning = useRef(false)

  const poll = async () => {
    try {
      const s = await api.get<RetrainStatus>('/ml/retrain/status')
      setStatus(s)
      if (s.running) { wasRunning.current = true; timer.current = window.setTimeout(poll, 3000) }
      else if (wasRunning.current) { wasRunning.current = false; onDone() }
    } catch (e) { setErr(e instanceof ApiError ? e.message : 'SERVER') }
  }
  useEffect(() => { void poll(); return () => window.clearTimeout(timer.current) }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setStarting(true); setErr(null)
    try {
      await api.post('/ml/retrain')
      wasRunning.current = true
      window.clearTimeout(timer.current)
      await poll()
    } catch (e) { setErr(e instanceof ApiError ? e.message : 'SERVER') } finally { setStarting(false) }
  }
  const running = !!status?.running
  const last = status?.last
  return (
    <div className="flex flex-wrap items-center gap-3">
      {running && <Badge tone="amber"><Spinner className="!h-3 !w-3" /> {t('pred.retraining')}</Badge>}
      {!running && last?.status === 'success' && <Badge tone="green"><CheckCircle2 className="h-3 w-3" /> {t('pred.retrainOk', { s: last.duration_s ?? 0, auc: (last.churn_auc ?? 0).toFixed(3) })}, <span className="num">{dateTime(last.finished)}</span></Badge>}
      {!running && last?.status === 'error' && <Badge tone="red">{t('pred.retrainFail')}: {last.error}</Badge>}
      {err && <Badge tone="red">{friendly(err)}</Badge>}
      <button className="btn-primary" onClick={start} disabled={running || starting}>{running || starting ? <Spinner /> : <RefreshCw className="h-4 w-4" />} {t('pred.retrain')}</button>
    </div>
  )
}

interface RegModel { model: string; description: string; validation_metric: string; active: { version: number; trained_at: string; validation_value: number | null } | null; versions: number }
function Versions() {
  const { t } = useI18n()
  const st = useApi(() => api.get<{ models: RegModel[] }>('/models'), [])
  return (
    <Card title={t('pred.versions')} subtitle={t('pred.versionsSub')}>
      {st.error && <ErrorBanner message={st.error} onRetry={st.reload} />}
      {st.loading && !st.data ? <Skeleton className="h-32" /> : st.data && (
        <Table><thead className="bg-card"><tr><th className="th">{t('mo.model')}</th><th className="th">{t('mo.active')}</th><th className="th text-end">{t('mo.validation')}</th><th className="th">{t('mo.trained')}</th></tr></thead>
          <tbody className="divide-y divide-line/60">{st.data.models.map((m) => <tr key={m.model}><td className="td"><div className="font-mono text-xs text-fg">{m.model}</div><div className="truncate text-[11px] text-muted">{m.description}</div></td><td className="td"><Badge tone="green">v{m.active?.version ?? '-'}</Badge> <span className="text-[11px] text-muted">/ {m.versions}</span></td><td className="td num text-end">{m.active?.validation_value ?? '-'}<div className="text-[11px] text-muted">{m.validation_metric}</div></td><td className="td num text-slate-400">{m.active ? dateTime(m.active.trained_at) : '-'}</td></tr>)}</tbody></Table>
      )}
    </Card>
  )
}
