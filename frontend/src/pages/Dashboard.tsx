import { useState, type ReactNode } from 'react'
import { motion } from 'framer-motion'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, XAxis, YAxis } from 'recharts'
import { Info, Sparkles, TrendingDown, TrendingUp } from 'lucide-react'
import { api } from '../api'
import { axisProps, C, ChartBox, LegendDots, PALETTE, tip } from '../components/charts'
import { Attention } from '../components/Attention'
import { KpiCard } from '../components/Kpi'
import { Badge, Card, CardSkeleton, Empty, ErrorBanner, PageHeader, Select, Skeleton, Table } from '../components/legacy'
import { useI18n } from '../context'
import { dateShort, gbp, gbpCompact, monthLabel, num, shortDay } from '../format'
import { useApi } from '../hooks'
import type { Key } from '../i18n'
import type { DashboardSummary, RiskLevel } from '../types'

const PERIODS = ['last_7d', 'last_30d', 'last_90d', 'last_365d', 'ytd', 'all'] as const
const riskTone = { healthy: 'green', amber: 'amber', risk: 'red' } as const

export default function Dashboard() {
  const { t, td } = useI18n()
  const [period, setPeriod] = useState<string>('last_30d')
  const [month, setMonth] = useState('')
  const { data, loading, error, reload } = useApi(() => api.get<DashboardSummary>('/dashboard/summary', { period, month: month || undefined }), [period, month])

  const controls = (
    <>
      <Select value={month ? 'custom' : period} onChange={(v) => { setMonth(''); setPeriod(v) }} className="w-44">
        {month && <option value="custom">{month}</option>}
        {PERIODS.map((p) => <option key={p} value={p}>{t(`period.${p}` as Key)}</option>)}
      </Select>
      <label className="flex items-center gap-2">
        <span className="sr-only">{t('dash.month')}</span>
        <input type={month ? 'month' : 'text'} placeholder={t('dash.month')} onFocus={(e) => { e.currentTarget.type = 'month' }} onBlur={(e) => { if (!e.currentTarget.value) e.currentTarget.type = 'text' }} className="input w-40" min="2009-12" max="2011-12" value={month} onChange={(e) => setMonth(e.target.value)} aria-label={t('dash.month')} />
      </label>
    </>
  )

  return (
    <>
      <PageHeader title={t('nav.command')} subtitle={t('dash.subtitle')} actions={controls} />
      <Attention />
      {error && <div className="mb-4"><ErrorBanner message={error} onRetry={reload} /></div>}
      {loading && !data && <DashboardSkeleton />}
      {data && <DashboardBody d={data} dim={loading} td={td} />}
    </>
  )
}

/** Rows enter one after another when the Command Center opens. */
function Rise({ i, children, className = '' }: { i: number; children: ReactNode; className?: string }) {
  return <div className={className} style={{ animation: 'fadeUp .8s cubic-bezier(.16,1,.3,1) both', animationDelay: `${200 + i * 110}ms` }}>{children}</div>
}

/** The first thing on screen: what this period says, in three plain sentences built from the live numbers. */
function Highlights({ d }: { d: DashboardSummary }) {
  const { lang } = useI18n()
  const ar = lang === 'ar'
  const rev = d.kpis.find((k) => k.key === 'revenue')
  const market = [...d.revenue_by_market].sort((a, b) => b.value - a.value)[0]
  const family = [...d.revenue_by_family].sort((a, b) => b.value - a.value)[0]
  const total = d.revenue_by_market.reduce((a, m) => a + m.value, 0)
  const up = (rev?.change_pct ?? 0) >= 0
  const items = [
    rev && { icon: up ? TrendingUp : TrendingDown, tone: up ? 'text-ok' : 'text-crit',
      text: ar ? `الإيرادات ${gbp(rev.value)}، ${up ? 'بزيادة' : 'بانخفاض'} ${Math.abs(rev.change_pct ?? 0).toFixed(1)}% عن الفترة السابقة`
        : `Revenue is ${gbp(rev.value)}, ${up ? 'up' : 'down'} ${Math.abs(rev.change_pct ?? 0).toFixed(1)}% on the previous period` },
    market && total > 0 && { icon: Sparkles, tone: 'text-cyan',
      text: ar ? `${market.name} يجلب ${((market.value / total) * 100).toFixed(0)}% من الإيرادات` : `${market.name} brings in ${((market.value / total) * 100).toFixed(0)}% of revenue` },
    family && { icon: Sparkles, tone: 'text-purple',
      text: ar ? `أقوى فئة منتجات: ${family.name} (${gbpCompact(family.value)})` : `Strongest product family: ${family.name} (${gbpCompact(family.value)})` },
  ].filter(Boolean) as { icon: typeof Sparkles; tone: string; text: string }[]
  if (!items.length) return null
  return (
    <div className="glass-strong relative overflow-hidden p-5 sm:p-6" style={{ animation: 'fadeUp .8s cubic-bezier(.16,1,.3,1) both' }}>
      <div className="dash-aurora pointer-events-none absolute inset-0" aria-hidden />
      <div className="relative">
        <div className="text-[12px] font-medium uppercase tracking-[0.14em] text-muted">{ar ? 'ملخص الفترة' : 'This period at a glance'}</div>
        <ul className="mt-3 grid gap-3 md:grid-cols-3">
          {items.map((it, i) => (
            <motion.li key={i} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.25 + i * 0.12, duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
              className="flex items-start gap-2.5 text-[15px] leading-snug text-fg">
              <it.icon className={`mt-0.5 h-4 w-4 shrink-0 ${it.tone}`} />{it.text}
            </motion.li>
          ))}
        </ul>
      </div>
    </div>
  )
}

/** 80% interval as a track with the point estimate marked on it. */
function ForecastRange({ lower, upper, point }: { lower: number; upper: number; point: number }) {
  const span = Math.max(upper - lower, 1)
  const at = Math.min(100, Math.max(0, ((point - lower) / span) * 100))
  return (
    <div className="mt-5" dir="ltr">
      <div className="relative h-2 rounded-full bg-primary/15">
        <div className="absolute inset-y-0 rounded-full bg-primary/40" style={{ left: '0%', right: '0%' }} />
        <span className="absolute top-1/2 h-4 w-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-card bg-primary shadow-sm" style={{ left: `${at}%` }} />
      </div>
      <div className="mt-2 flex justify-between text-xs text-muted">
        <span className="num">{gbp(lower)}</span>
        <span className="num">{gbp(upper)}</span>
      </div>
    </div>
  )
}

function DashboardSkeleton() {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-28" />)}</div>
      <div className="grid gap-4 lg:grid-cols-3"><div className="lg:col-span-2"><CardSkeleton /></div><CardSkeleton /></div>
    </div>
  )
}

function DashboardBody({ d, dim, td }: { d: DashboardSummary; dim: boolean; td: (p: string, v: string, f?: string) => string }) {
  const { t } = useI18n()
  const grain = d.period.grain
  const fmtX = (s: string) => (grain === 'month' ? monthLabel(s) : shortDay(s))
  const prevLabel = t('dash.vsPrevious', { start: dateShort(d.previous_period.start), end: dateShort(d.previous_period.end) })
  const marketTotal = d.revenue_by_market.reduce((a, m) => a + m.value, 0)
  const funnelMax = Math.max(...d.funnel.map((f) => f.value), 1)

  return (
    <div className={`space-y-4 transition-opacity ${dim ? 'opacity-60' : ''}`}>
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <Badge tone="blue">{d.period.label}</Badge>
        <span className="num">{dateShort(d.period.start)} - {dateShort(d.period.end)}</span>
      </div>

      <Highlights d={d} />

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {d.kpis.map((k, i) => (
          <KpiCard
            key={k.key}
            index={i}
            hintKey={k.key}
            label={td('kpi', k.key, k.label)}
            unit={k.unit}
            value={k.value}
            change={k.change_pct}
            estimated={k.estimated}
            invert={k.key === 'cancellation_rate_pct'}
            previousLabel={t('dash.vsShort')}
          />
        ))}
      </div>
      <p className="-mt-1 text-xs text-muted">{prevLabel}</p>

      <Rise i={1} className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={t('dash.revenueTrend')} subtitle={t('dash.revenueTrendSub')}
          action={<LegendDots items={[{ label: t('kpi.revenue'), color: C.cyan }, { label: t('kpi.est_profit'), color: C.blue }]} />}>
          {d.revenue_trend.length === 0 ? <Empty title={t('common.noData')} /> : (
            <ChartBox height={300}>
              <AreaChart data={d.revenue_trend} margin={{ left: 0, right: 8, top: 8 }}>
                <defs>
                  <linearGradient id="gRev" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={C.cyan} stopOpacity={0.28} /><stop offset="1" stopColor={C.cyan} stopOpacity={0} /></linearGradient>
                  <linearGradient id="gProf" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={C.blue} stopOpacity={0.22} /><stop offset="1" stopColor={C.blue} stopOpacity={0} /></linearGradient>
                </defs>
                <CartesianGrid stroke={C.grid} vertical={false} />
                <XAxis dataKey="period" tickFormatter={fmtX} {...axisProps} minTickGap={24} />
                <YAxis tickFormatter={gbpCompact} {...axisProps} width={56} />
                {tip((v) => gbp(v), fmtX)}
                <Area type="monotone" dataKey="revenue" name={t('kpi.revenue')} stroke={C.cyan} strokeWidth={2.25} fill="url(#gRev)" animationBegin={250} animationDuration={1600} animationEasing="ease-out" activeDot={{ r: 4, strokeWidth: 2, stroke: 'rgb(var(--card))' }} />
                <Area type="monotone" dataKey="est_profit" name={t('kpi.est_profit')} stroke={C.blue} strokeWidth={2.25} fill="url(#gProf)" animationBegin={500} animationDuration={1600} animationEasing="ease-out" activeDot={{ r: 4, strokeWidth: 2, stroke: 'rgb(var(--card))' }} />
              </AreaChart>
            </ChartBox>
          )}
        </Card>

        <Card title={t('dash.marketSplit')} subtitle={t('dash.marketSplitSub')}>
          {d.revenue_by_market.length === 0 ? <Empty title={t('common.noData')} /> : (
            <>
              <div className="relative">
                <ChartBox height={210}>
                  <PieChart>
                    <Pie data={d.revenue_by_market} dataKey="value" nameKey="name" innerRadius="70%" outerRadius="92%" paddingAngle={2} cornerRadius={6} stroke="none" startAngle={90} endAngle={-270} animationBegin={350} animationDuration={1400} animationEasing="ease-out">
                      {d.revenue_by_market.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
                    </Pie>
                    {tip((v) => gbp(v))}
                  </PieChart>
                </ChartBox>
                <div className="pointer-events-none absolute inset-0 grid place-items-center text-center">
                  <div>
                    <div className="num text-xl font-semibold tracking-[-0.03em] text-fg">{gbpCompact(marketTotal)}</div>
                    <div className="text-xs text-muted">{t('kpi.revenue')}</div>
                  </div>
                </div>
              </div>
              <ul className="mt-2 space-y-1.5 text-sm">
                {d.revenue_by_market.map((m, i) => (
                  <li key={m.name} className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} />
                    <span className="truncate text-muted">{m.name}</span>
                    <span className="num ms-auto font-medium text-fg">{gbp(m.value)}</span>
                    <span className="num w-12 text-end text-xs text-muted">{marketTotal ? ((m.value / marketTotal) * 100).toFixed(1) : 0}%</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>
      </Rise>

      <Rise i={2} className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={t('dash.productFamily')} subtitle={t('dash.productFamilySub')}>
          {d.revenue_by_family.length === 0 ? <Empty title={t('common.noData')} /> : (
            <ChartBox height={Math.max(240, d.revenue_by_family.length * 34)}>
              <BarChart data={d.revenue_by_family} layout="vertical" margin={{ left: 8, right: 16 }} barCategoryGap="28%">
                <CartesianGrid stroke={C.grid} horizontal={false} />
                <XAxis type="number" tickFormatter={gbpCompact} {...axisProps} />
                <YAxis type="category" dataKey="name" width={150} {...axisProps} tick={{ ...axisProps.tick, fontSize: 12 }} interval={0} />
                {tip((v) => gbp(v))}
                <Bar dataKey="value" name={t('kpi.revenue')} radius={[0, 999, 999, 0]} fill={C.blue} animationBegin={450} animationDuration={1400} animationEasing="ease-out">
                  {d.revenue_by_family.map((_, i) => <Cell key={i} fill={C.blue} fillOpacity={Math.max(0.35, 1 - i * 0.07)} />)}
                </Bar>
              </BarChart>
            </ChartBox>
          )}
        </Card>

        <Card title={t('dash.funnel')} subtitle={t('dash.funnelSub')}>
          <ul className="space-y-5 pt-1">
            {d.funnel.map((f, i) => (
              <li key={f.stage}>
                <div className="mb-1 flex justify-between text-xs">
                  <span className="text-muted">{td('funnel', f.stage)}</span>
                  <span className="num font-medium text-fg">{num(f.value)} <span className="font-normal text-muted">({((f.value / funnelMax) * 100).toFixed(0)}%)</span></span>
                </div>
                <div className="h-2.5 overflow-hidden rounded-full bg-surface">
                  <motion.div className="h-full rounded-full bg-gradient-to-r from-cyan to-primary rtl:bg-gradient-to-l" style={{ opacity: 1 - i * 0.15 }}
                    initial={{ width: 0 }} whileInView={{ width: `${(f.value / funnelMax) * 100}%` }} viewport={{ once: true, amount: 0.6 }} transition={{ delay: 0.15 + i * 0.12, duration: 1.1, ease: [0.16, 1, 0.3, 1] }} />
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </Rise>

      <Rise i={3} className="grid gap-4 xl:grid-cols-2">
        <Card title={t('dash.topProducts')}>
          <Table>
            <thead><tr><th className="th">{t('dash.product')}</th><th className="th text-end">{t('kpi.revenue')}</th><th className="th text-end">{t('dash.units')}</th></tr></thead>
            <tbody className="divide-y divide-line/60">
              {d.top_products.map((p) => (
                <tr key={p.stock_code} className="hover:bg-surface/50">
                  <td className="td"><div className="max-w-[18rem] truncate font-medium capitalize" title={p.description}>{p.description.toLowerCase()}</div><div className="mt-0.5 text-xs text-muted">{p.product_family}, <span className="num">{p.stock_code}</span></div></td>
                  <td className="td num text-end">{gbp(p.revenue)}</td>
                  <td className="td num text-end">{num(p.units)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>

        <Card title={t('dash.topCustomers')} subtitle={t('dash.noPii')}>
          <Table>
            <thead><tr><th className="th">{t('cust.id')}</th><th className="th">{t('cust.country')}</th><th className="th text-end">{t('kpi.revenue')}</th><th className="th text-end">{t('kpi.orders')}</th><th className="th">{t('cust.risk')}</th></tr></thead>
            <tbody className="divide-y divide-line/60">
              {d.top_customers.map((c) => (
                <tr key={c.customer_id} className="hover:bg-surface/50">
                  <td className="td num font-medium">{c.customer_id}</td>
                  <td className="td text-muted">{c.country}</td>
                  <td className="td num text-end">{gbp(c.revenue)}</td>
                  <td className="td num text-end">{num(c.orders)}</td>
                  <td className="td">{c.risk_level ? <Badge tone={riskTone[c.risk_level as RiskLevel] ?? 'slate'}>{td('risk', c.risk_level)}</Badge> : <span className="text-muted">-</span>}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      </Rise>

      <Rise i={4} className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={t('dash.topCountries')}>
          <Table>
            <thead><tr><th className="th">{t('cust.country')}</th><th className="th text-end">{t('kpi.revenue')}</th><th className="th text-end">{t('kpi.orders')}</th><th className="th text-end">{t('dash.customers')}</th></tr></thead>
            <tbody className="divide-y divide-line/60">
              {d.top_countries.map((c) => (
                <tr key={c.country} className="hover:bg-surface/50">
                  <td className="td font-medium">{c.country}</td>
                  <td className="td num text-end">{gbp(c.revenue)}</td>
                  <td className="td num text-end">{num(c.orders)}</td>
                  <td className="td num text-end">{num(c.customers)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>

        <Card title={t('dash.forecast')} subtitle={d.forecast ? t('dash.forecastRange', { start: dateShort(d.forecast.start), end: dateShort(d.forecast.end) }) : undefined}
          action={<Sparkles className="h-4 w-4 text-purple" />}>
          {d.forecast ? (
            <div>
              <div className="num text-[34px] font-semibold leading-none tracking-[-0.035em] text-fg">{gbp(d.forecast.total)}</div>
              <p className="mt-2 text-xs text-muted">{t('dash.forecastBand')}</p>
              <ForecastRange lower={d.forecast.lower} upper={d.forecast.upper} point={d.forecast.total} />
              <p className="mt-4 text-xs text-muted">{t('dash.modelVersion')}: <span className="num">{d.forecast.version}</span></p>
            </div>
          ) : <Empty title={t('common.noData')} />}
        </Card>
      </Rise>

      <div className="flex items-start gap-3 rounded-2xl border border-line/70 bg-card/40 px-4 py-3 text-sm text-muted">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
        <span>{d.data_note}</span>
      </div>
    </div>
  )
}
