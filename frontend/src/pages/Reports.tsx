import { useState } from 'react'
import { Download, ExternalLink, FileText, Printer } from 'lucide-react'
import { api } from '../api'
import { Async, download, SkeletonBlock, toCsv } from '../components/bits'
import { Delta, formatValue } from '../components/Kpi'
import { Badge, Card, Empty, ErrorBanner, PageHeader, Skeleton, Table, Tabs as SegTabs } from '../components/legacy'
import { Button } from '../components/ui/button'
import { useI18n } from '../context'
import { dateShort, gbp } from '../format'
import { useApi } from '../hooks'
import type { ReportItem, WeeklyKpis } from '../types'

function ReportsCard() {
  const { t } = useI18n()
  const { data, loading, error, reload } = useApi(() => api.get<{ items: ReportItem[] }>('/reports', { limit: 5 }), [])
  const latest = data?.items[0]
  return (
    <Card title={<span className="flex items-center gap-2"><FileText className="h-4 w-4 text-primary" /> {t('auto.latestReport')}</span>}>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data ? <Skeleton className="h-40" /> : !latest ? <Empty title={t('auto.noReports')} hint={t('auto.noReportsHint')} /> : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2"><Badge tone="blue">{latest.report_type}</Badge><span className="num text-xs text-slate-400">{dateShort(latest.period_start)} - {dateShort(latest.period_end)}</span></div>
          {latest.summary && <SummaryList text={latest.summary} />}
          {latest.chart_urls && <div className="grid gap-3 sm:grid-cols-2">{Object.entries(latest.chart_urls).map(([k, u]) => <ChartImage key={k} url={u} alt={k} />)}</div>}
          {data.items.length > 1 && <ul className="space-y-1 border-t border-line pt-3 text-xs text-slate-400">{data.items.slice(1).map((r) => <li key={r.report_id} className="num">{r.report_type}, {dateShort(r.period_start)} - {dateShort(r.period_end)}</li>)}</ul>}
        </div>
      )}
    </Card>
  )
}

/** The digest arrives as "• *Label*: text • *Label*: text"; show it as a calm list with the label emphasised. */
function SummaryList({ text }: { text: string }) {
  const parts = text.split(/\s*•\s*/).map((x) => x.trim()).filter(Boolean)
  if (parts.length < 2) return <p className="text-sm leading-relaxed text-fg/80">{text.replace(/\*/g, '')}</p>
  return (
    <ul className="divide-y divide-line/60 text-sm">
      {parts.map((p, i) => {
        const m = p.match(/^\*([^*]+)\*:?\s*(.*)$/)
        return (
          <li key={i} className="flex flex-col gap-0.5 py-2 sm:flex-row sm:gap-4" dir="auto">
            {m && <span className="shrink-0 font-medium text-fg sm:w-48">{m[1]}</span>}
            <span className="min-w-0 text-fg/80">{(m ? m[2] : p).replace(/\*/g, '')}</span>
          </li>
        )
      })}
    </ul>
  )
}

function ChartImage({ url, alt }: { url: string; alt: string }) {
  const [failed, setFailed] = useState(false)
  const { t } = useI18n()
  if (failed) return <a href={url} target="_blank" rel="noreferrer" className="flex items-center gap-2 rounded-xl border border-line p-3 text-xs text-slate-400 hover:text-fg"><ExternalLink className="h-3.5 w-3.5" /> {alt} - {t('auto.openChart')}</a>
  return <a href={url} target="_blank" rel="noreferrer"><img src={url} alt={alt} loading="lazy" onError={() => setFailed(true)} className="max-h-64 w-full rounded-xl border border-line/70 bg-card object-contain" /></a>
}


function Weekly() {
  const { t, td } = useI18n()
  const [ref, setRef] = useState('')
  const st = useApi(() => api.get<WeeklyKpis>('/reports/weekly-kpis', { reference_date: ref || undefined }), [ref])
  const csv = (d: WeeklyKpis) => download(`weekly_kpis_${d.period_start}_${d.period_end}.csv`, toCsv([
    ['metric', 'unit', 'current', 'previous', 'change_pct', 'estimated'], ...d.metrics.map((m) => [m.key, m.unit, m.current, m.previous, m.change_pct, m.estimated ? 'estimated' : '']),
    [], ['top_products'], ...d.top_products.map((p) => [p.description, p.revenue, p.units]), [], ['top_countries'], ...d.top_countries.map((p) => [p.country, p.revenue]), [], ['note', d.data_note]]))
  return (
    <Card title={t('rep.weekly')} subtitle={st.data ? `${dateShort(st.data.period_start)} - ${dateShort(st.data.period_end)} (${t('auto.vs')} ${dateShort(st.data.previous_start)} - ${dateShort(st.data.previous_end)})` : undefined}
      action={<div className="flex items-center gap-2 print:hidden"><input type="date" className="input w-40" min="2009-12-08" max="2011-12-09" value={ref} onChange={(e) => setRef(e.target.value)} aria-label={t('rep.refDate')} />
        <Button variant="outline" size="sm" disabled={!st.data} onClick={() => st.data && csv(st.data)}><Download className="h-3.5 w-3.5" />CSV</Button><Button variant="outline" size="sm" disabled={!st.data} onClick={() => window.print()}><Printer className="h-3.5 w-3.5" />{t('wi.print')}</Button></div>}>
      <Async state={st} skeleton={<SkeletonBlock rows={5} h="h-9" />}>
        {(data) => (
          <div className="space-y-4">
            <p className="rounded-xl bg-surface/50 p-3 text-sm leading-relaxed text-slate-300">{data.deterministic_summary}</p>
            <Table>
              <thead><tr><th className="th">{t('auto.metric')}</th><th className="th text-end">{t('auto.current')}</th><th className="th text-end">{t('auto.previous')}</th><th className="th text-end">{t('auto.change')}</th></tr></thead>
              <tbody className="divide-y divide-line/60">
                {data.metrics.map((m) => (
                  <tr key={m.key}><td className="td">{td('kpi', m.key, m.label)} {m.estimated && <Badge tone="amber">{t('common.estimated')}</Badge>}</td><td className="td num text-end font-medium">{formatValue(m.unit, m.current)}</td><td className="td num text-end text-slate-400">{m.previous === null ? '-' : formatValue(m.unit, m.previous)}</td><td className="td text-end"><Delta value={m.change_pct} invert={m.key === 'cancellation_rate_pct'} /></td></tr>
                ))}
              </tbody>
            </Table>
            <div className="grid gap-3 sm:grid-cols-2">
              <div><h4 className="label">{t('dash.topProducts')}</h4><ul className="space-y-1 text-sm">{data.top_products.map((p) => <li key={p.description} className="flex justify-between gap-2"><span className="truncate capitalize text-fg/80">{p.description.toLowerCase()}</span><span className="num text-slate-100">{gbp(p.revenue)}</span></li>)}</ul></div>
              <div><h4 className="label">{t('dash.topCountries')}</h4><ul className="space-y-1 text-sm">{data.top_countries.map((p) => <li key={p.country} className="flex justify-between gap-2"><span className="truncate text-slate-300">{p.country}</span><span className="num text-slate-100">{gbp(p.revenue)}</span></li>)}</ul></div>
            </div>
            <p className="text-xs text-muted">{data.data_note}</p>
          </div>
        )}
      </Async>
    </Card>
  )
}

interface DailyRes { period: { start: string; end: string; label: string }; kpis: { key: string; label: string; unit: string; value: number; previous: number; change_pct: number | null; estimated: boolean }[]; revenue_trend: { period: string; revenue: number; est_profit: number; orders: number }[] }
function Daily() {
  const { t, td } = useI18n()
  const st = useApi(() => api.get<DailyRes>('/dashboard/summary', { period: 'last_7d' }), [])
  return (
    <Card title={t('rep.daily')} subtitle={st.data ? `${dateShort(st.data.period.start)} - ${dateShort(st.data.period.end)}` : undefined}
      action={<div className="print:hidden"><Button variant="outline" size="sm" disabled={!st.data} onClick={() => st.data && download('daily_7d.csv', toCsv([['date', 'revenue', 'est_profit', 'orders'], ...st.data.revenue_trend.map((r) => [r.period, r.revenue, r.est_profit, r.orders])]))}><Download className="h-3.5 w-3.5" />CSV</Button></div>}>
      <Async state={st} skeleton={<SkeletonBlock rows={5} h="h-9" />}>
        {(d) => (
          <div className="grid gap-4 lg:grid-cols-2">
            <Table><thead><tr><th className="th">{t('auto.metric')}</th><th className="th text-end">{t('auto.current')}</th><th className="th text-end">{t('auto.change')}</th></tr></thead>
              <tbody className="divide-y divide-line/60">{d.kpis.map((m) => <tr key={m.key}><td className="td">{td('kpi', m.key, m.label)}</td><td className="td num text-end">{formatValue(m.unit, m.value)}</td><td className="td text-end"><Delta value={m.change_pct} invert={m.key === 'cancellation_rate_pct'} /></td></tr>)}</tbody></Table>
            <Table><thead><tr><th className="th">{t('common.date')}</th><th className="th text-end">{t('rep.revenue')}</th><th className="th text-end">{t('rep.orders')}</th></tr></thead>
              <tbody className="divide-y divide-line/60">{d.revenue_trend.map((r) => <tr key={r.period}><td className="td num">{dateShort(r.period)}</td><td className="td num text-end">{gbp(r.revenue)}</td><td className="td num text-end">{r.orders}</td></tr>)}</tbody></Table>
          </div>
        )}
      </Async>
    </Card>
  )
}

export default function Reports() {
  const { t } = useI18n()
  const [tab, setTab] = useState<'weekly' | 'daily'>('weekly')
  return (
    <>
      <PageHeader title={t('nav.reports')} subtitle={t('rep.subtitle')} actions={<SegTabs value={tab} onChange={setTab} items={[{ id: 'weekly', label: t('rep.weekly') }, { id: 'daily', label: t('rep.daily') }]} />} />
      <div className="space-y-4">{tab === 'weekly' ? <Weekly /> : <Daily />}<ReportsCard /></div>
    </>
  )
}
