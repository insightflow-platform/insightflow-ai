import { useEffect, useState } from 'react'
import { Bar, CartesianGrid, ComposedChart, Line, LineChart, ReferenceLine, XAxis, YAxis } from 'recharts'
import { ChevronLeft, ChevronRight, Search, ShieldCheck, Users } from 'lucide-react'
import { api } from '../api'
import { axisProps, C, ChartBox, Gauge, LegendDots, tip } from '../components/charts'
import { Badge, Card, Collapsible, Drawer, Empty, ErrorBanner, PageHeader, Select, Skeleton, Table, type Tone } from '../components/legacy'
import { useI18n } from '../context'
import { compact, dateShort, gbp, monthLabel, num, ratioPct } from '../format'
import { useApi } from '../hooks'
import type { Key } from '../i18n'
import type { CustomerDetail, CustomerDriver, CustomerList, RiskLevel } from '../types'

const PAGE = 25
const LEVELS: RiskLevel[] = ['healthy', 'amber', 'risk']
export const RISK_TONE: Record<RiskLevel, Tone> = { healthy: 'green', amber: 'amber', risk: 'red' }
const RISK_COLOR: Record<RiskLevel, string> = { healthy: C.green, amber: C.amber, risk: C.rose }

function useDebounced<T>(v: T, ms = 400): T {
  const [d, setD] = useState(v)
  useEffect(() => { const id = setTimeout(() => setD(v), ms); return () => clearTimeout(id) }, [v, ms])
  return d
}

export default function Customers() {
  const { t, td } = useI18n()
  const [risk, setRisk] = useState('')
  const [country, setCountry] = useState('')
  const [search, setSearch] = useState('')
  const [minRev, setMinRev] = useState('')
  const [sort, setSort] = useState('risk')
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState<string | null>(null)
  const dSearch = useDebounced(search.trim())
  const dMin = useDebounced(minRev)

  useEffect(() => setPage(0), [risk, country, dSearch, dMin, sort])
  const { data, loading, error, reload } = useApi(
    () => api.get<CustomerList>('/customers', { risk_level: risk, country, search: dSearch, min_revenue: dMin, sort, limit: PAGE, offset: page * PAGE }),
    [risk, country, dSearch, dMin, sort, page],
  )
  // Keep the summary of the first (unfiltered-by-page) load stable while paging/filtering.
  const [summary, setSummary] = useState<CustomerList['summary'] | null>(null)
  const [countries, setCountries] = useState<string[]>([])
  useEffect(() => { if (data) { setSummary(data.summary); if (data.countries.length) setCountries(data.countries) } }, [data])

  const trend = summary?.portfolio_trend ?? []

  const total = summary?.customers ?? 0
  const share = total && summary ? summary.levels.risk / total : 0
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE)) : 1

  return (
    <>
      <PageHeader title={t('cust.title')} subtitle={t('cust.subtitle')} />
      {error && <div className="mb-4"><ErrorBanner message={error} onRetry={reload} /></div>}

      <div className="mb-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <Card title={t('cust.gauge')} subtitle={summary ? t('cust.snapshot', { date: dateShort(summary.snapshot_date) }) : undefined}>
          {!summary ? <Skeleton className="h-40" /> : (
            <>
              <Gauge value={share} label={ratioPct(share, 1)} sub={t('cust.shareAtRisk')} color={share >= 0.4 ? C.rose : share >= 0.25 ? C.amber : C.green} height={170} />
              <div className="mt-3 rounded-xl bg-surface/50 p-3 text-sm">
                <div className="text-xs text-slate-400">{t('cust.riskRevenue')}</div>
                <div className="num text-lg font-semibold text-fg">{gbp(summary.lifetime_revenue_of_risk_customers)}</div>
              </div>
            </>
          )}
        </Card>
        <div className="grid gap-4 sm:grid-cols-3">
          {LEVELS.map((l) => {
            const n = summary?.levels[l] ?? 0
            const active = risk === l
            return (
              <button key={l} onClick={() => setRisk(active ? '' : l)} aria-pressed={active} className={`glass p-4 text-start transition hover:bg-surface/60 ${active ? 'ring-2 ring-fg/30' : ''}`}>
                <div className="flex items-center gap-2 text-[13px] font-medium text-muted"><span className="h-2.5 w-2.5 rounded-full" style={{ background: RISK_COLOR[l] }} />{td('risk', l)}</div>
                {summary ? <div className="num mt-2 text-3xl font-semibold text-fg">{num(n)}</div> : <Skeleton className="mt-3 h-8 w-20" />}
                <div className="num mt-1 text-xs text-muted">{total ? ratioPct(n / total, 1) : '-'}, {t(`cust.thr.${l}` as Key)}</div>
                <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-surface/50"><div className="h-full rounded-full" style={{ width: `${total ? (n / total) * 100 : 0}%`, background: RISK_COLOR[l] }} /></div>
              </button>
            )
          })}
          <Card className="sm:col-span-3" title={t('cust.trend')} subtitle={t('cust.trendSub')}
            action={<LegendDots items={[{ label: td('risk', 'healthy'), color: C.green }, { label: td('risk', 'amber'), color: C.amber }, { label: td('risk', 'risk'), color: C.rose }, { label: t('cust.avgChurn'), color: C.purple }]} />}>
            {trend.length < 2 ? <Empty title={t('common.noData')} /> : (
              <ChartBox height={220}>
                <ComposedChart data={trend} margin={{ left: 0, right: 0, top: 6 }}>
                  <CartesianGrid stroke={C.grid} vertical={false} />
                  <XAxis dataKey="date" tickFormatter={monthLabel} {...axisProps} />
                  <YAxis yAxisId="n" tickFormatter={compact} {...axisProps} width={40} />
                  <YAxis yAxisId="p" orientation="right" domain={[0, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} {...axisProps} width={42} />
                  {tip((v, n) => (n === t('cust.avgChurn') ? ratioPct(v, 1) : num(v)), dateShort)}
                  <Bar yAxisId="n" dataKey="healthy" name={td('risk', 'healthy')} stackId="s" fill={C.green} fillOpacity={0.85} />
                  <Bar yAxisId="n" dataKey="amber" name={td('risk', 'amber')} stackId="s" fill={C.amber} fillOpacity={0.85} />
                  <Bar yAxisId="n" dataKey="risk" name={td('risk', 'risk')} stackId="s" fill={C.rose} fillOpacity={0.85} radius={[6, 6, 0, 0]} />
                  <Line yAxisId="p" type="monotone" dataKey="avg_p" name={t('cust.avgChurn')} stroke={C.purple} strokeWidth={2.5} dot={{ r: 3, fill: C.purple }} />
                </ComposedChart>
              </ChartBox>
            )}
          </Card>
        </div>
      </div>

      <Card title={t('cust.list')} subtitle={t('cust.noPii')}>
        <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Select label={t('cust.risk')} value={risk} onChange={setRisk}><option value="">{t('common.all')}</option>{LEVELS.map((l) => <option key={l} value={l}>{td('risk', l)}</option>)}</Select>
          <Select label={t('cust.country')} value={country} onChange={setCountry}><option value="">{t('common.all')}</option>{countries.map((c) => <option key={c} value={c}>{c}</option>)}</Select>
          <label><span className="label">{t('cust.search')}</span><div className="relative"><Search className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" /><input className="input ps-9" value={search} maxLength={20} onChange={(e) => setSearch(e.target.value)} placeholder={t('cust.searchPh')} inputMode="numeric" /></div></label>
          <label><span className="label">{t('cust.minRevenue')}</span><input className="input" type="number" min={0} step={100} value={minRev} onChange={(e) => setMinRev(e.target.value)} placeholder="0" /></label>
          <Select label={t('cust.sort')} value={sort} onChange={setSort}><option value="risk">{t('cust.sortRisk')}</option><option value="revenue">{t('cust.sortRevenue')}</option><option value="recent">{t('cust.sortRecent')}</option></Select>
        </div>

        {loading && !data ? <div className="space-y-2">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-11" />)}</div>
          : data && data.items.length === 0 ? <Empty title={t('cust.empty')} hint={t('cust.emptyHint')} icon={<Users className="h-8 w-8" />} /> : data && (
            <div className={loading ? 'opacity-60 transition-opacity' : ''}>
              <Table>
                <thead><tr>
                  <th className="th">{t('cust.id')}</th><th className="th">{t('cust.country')}</th><th className="th">{t('cust.churnProb')}</th><th className="th">{t('cust.risk')}</th>
                  <th className="th text-end">{t('kpi.revenue')}</th><th className="th text-end">{t('kpi.orders')}</th><th className="th">{t('cust.lastOrder')}</th><th className="th">{t('cust.topDriver')}</th>
                </tr></thead>
                <tbody className="divide-y divide-line/60">
                  {data.items.map((c) => (
                    <tr key={c.customer_id} onClick={() => setSelected(c.customer_id)} onKeyDown={(e) => e.key === 'Enter' && setSelected(c.customer_id)} tabIndex={0} className="cursor-pointer hover:bg-surface/50">
                      <td className="td num font-medium">{c.customer_id}</td>
                      <td className="td"><div>{c.country}</div><div className="text-xs text-muted">{c.market}</div></td>
                      <td className="td"><div className="flex items-center gap-2"><div className="h-1.5 w-20 overflow-hidden rounded-full bg-surface"><div className="h-full rounded-full" style={{ width: `${c.churn_probability * 100}%`, background: RISK_COLOR[c.risk_level] }} /></div><span className="num text-xs">{ratioPct(c.churn_probability, 1)}</span></div></td>
                      <td className="td"><Badge tone={RISK_TONE[c.risk_level]}>{td('risk', c.risk_level)}</Badge></td>
                      <td className="td num text-end">{gbp(c.revenue)}</td>
                      <td className="td num text-end">{num(c.orders)}</td>
                      <td className="td num whitespace-nowrap text-slate-400">{dateShort(c.last_order)}</td>
                      <td className="td max-w-[14rem] truncate text-slate-400" title={c.top_drivers[0]?.label}>{c.top_drivers[0] ? `${c.top_drivers[0].label} (${c.top_drivers[0].value})` : '-'}</td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-400">
                <span className="num">{t('cust.showing', { from: page * PAGE + 1, to: page * PAGE + data.items.length, total: num(data.total) })}</span>
                <div className="flex items-center gap-2">
                  <button className="btn-ghost !px-2.5" disabled={page === 0} onClick={() => setPage(page - 1)} aria-label={t('common.prev')}><ChevronLeft className="h-4 w-4 rtl:rotate-180" /></button>
                  <span className="num">{page + 1} / {num(pages)}</span>
                  <button className="btn-ghost !px-2.5" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)} aria-label={t('common.next')}><ChevronRight className="h-4 w-4 rtl:rotate-180" /></button>
                </div>
              </div>
            </div>
          )}
      </Card>

      <Drawer open={!!selected} onClose={() => setSelected(null)} title={t('cust.detail', { id: selected ?? '' })} width="max-w-lg">
        {selected && <CustomerPanel id={selected} />}
      </Drawer>
    </>
  )
}

function CustomerPanel({ id }: { id: string }) {
  const { t, td } = useI18n()
  const { data, loading, error, reload } = useApi(() => api.get<CustomerDetail>(`/customers/${encodeURIComponent(id)}`), [id])
  if (error) return <ErrorBanner message={error} onRetry={reload} />
  if (loading || !data) return <div className="space-y-3"><Skeleton className="h-40" /><Skeleton className="h-32" /><Skeleton className="h-40" /></div>
  if (!data.found) return <Empty title={t('cust.notFound')} />
  const maxAbs = Math.max(...data.drivers.map((d) => Math.abs(d.shap)), 0.01)
  return (
    <div className="space-y-5">
      <div className="text-center">
        <Gauge value={data.churn_probability} label={ratioPct(data.churn_probability, 1)} sub={t('cust.churnProb')} height={170} />
        <div className="mt-3 flex items-center justify-center gap-2"><Badge tone={RISK_TONE[data.risk_level]}>{td('risk', data.risk_level)}</Badge><span className="num text-xs text-muted">{t('cust.snapshot', { date: dateShort(data.snapshot_date) })}</span></div>
      </div>

      <section>
        <h4 className="label">{t('cust.drivers')}</h4>
        <p className="mb-3 text-xs text-muted">{t('cust.driversHint')}</p>
        <ul className="space-y-3">
          {data.drivers.map((d: CustomerDriver) => {
            const up = d.shap > 0
            return (
              <li key={d.feature}>
                <div className="mb-1 flex items-baseline justify-between gap-2 text-sm"><span className="text-slate-200">{d.label}</span><span className="num text-xs text-slate-400">{d.value}</span></div>
                <div className="relative h-5 rounded-md bg-surface/50" dir="ltr">
                  <div className="absolute inset-y-0 left-1/2 w-px bg-fg/20" />
                  <div className="absolute inset-y-0 rounded-md" style={{ background: up ? C.rose : C.green, width: `${(Math.abs(d.shap) / maxAbs) * 50}%`, [up ? 'left' : 'right']: '50%' }} />
                </div>
                <div className={`num mt-0.5 text-xs ${up ? 'text-rose-400' : 'text-emerald-400'}`} dir="ltr">{up ? '+' : ''}{d.shap.toFixed(3)}, {up ? t('cust.raises') : t('cust.lowers')}</div>
              </li>
            )
          })}
        </ul>
      </section>

      {data.risk_trend.length > 1 && (
        <section>
          <h4 className="label">{t('cust.riskTrend')}</h4>
          <ChartBox height={170}>
            <LineChart data={data.risk_trend} margin={{ left: 0, right: 10, top: 6 }}>
              <CartesianGrid stroke={C.grid} vertical={false} />
              <XAxis dataKey="date" tickFormatter={monthLabel} {...axisProps} />
              <YAxis domain={[0, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} {...axisProps} width={42} />
              <ReferenceLine y={0.55} stroke={C.amber} strokeDasharray="4 4" />
              <ReferenceLine y={0.78} stroke={C.rose} strokeDasharray="4 4" />
              {tip((v) => ratioPct(v, 1), dateShort)}
              <Line type="monotone" dataKey="p" name={t('cust.churnProb')} stroke={C.purple} strokeWidth={2.5} dot={{ r: 3, fill: C.purple }} />
            </LineChart>
          </ChartBox>
        </section>
      )}

      <Collapsible title={t('cust.features')} icon={<ShieldCheck className="h-4 w-4 text-slate-400" />}>
        <dl className="space-y-1.5 text-xs">
          {Object.entries(data.feature_meanings).map(([k, v]) => (
            <div key={k} className="flex justify-between gap-3"><dt className="font-mono text-muted" dir="ltr">{k}</dt><dd className="text-end text-slate-300">{v}</dd></div>
          ))}
        </dl>
      </Collapsible>
      <p className="text-xs text-muted">{data.model}</p>
    </div>
  )
}
