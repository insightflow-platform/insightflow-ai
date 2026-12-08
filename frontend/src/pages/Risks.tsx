import { useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { api } from '../api'
import { Async, SevBadge, SkeletonBlock, Stat, useAction } from '../components/bits'
import { Badge, Card, PageHeader, Select, Table, Tabs as SegTabs } from '../components/legacy'
import { Button } from '../components/ui/button'
import { EmptyState } from '../components/ui/empty-state'
import { useAuth, useI18n } from '../context'
import { gbp, num, plainPct } from '../format'
import { useApi } from '../hooks'
import { cn } from '../lib/cn'

interface Risk { risk_id: number; category: string; title: string; description: string; severity: string; likelihood: number; confidence: number; impact_gbp: number | null; impact_note: string | null; status: string; last_seen: string }
interface Heat { severities: string[]; likelihood_buckets: string[]; bucket_definition: string; total_risks: number; cells: Record<string, Record<string, { count: number; known_impact_gbp: number; risk_ids: number[] }>> }
const SEV_BG: Record<string, string> = { critical: '--crit', high: '--warn', medium: '--primary', low: '--muted' }

export default function Risks() {
  const { t, td } = useI18n()
  const { can } = useAuth()
  const { busy, run } = useAction()
  const [cat, setCat] = useState('all')
  const [status, setStatus] = useState('open')
  const [sevF, setSevF] = useState('all')
  const [cell, setCell] = useState<{ sev: string; b: string } | null>(null)
  const heat = useApi(() => api.get<Heat>('/risks/heatmap'), [])
  const list = useApi(() => api.get<{ total: number; known_impact_gbp: number; items: Risk[]; note: string }>('/risks', { limit: 200 }), [])
  const refresh = async () => { if (await run('refresh', () => api.post('/risks/refresh'), t('risk.refreshed'))) { heat.reload(); list.reload() } }
  const setSt = async (id: number, s: string) => { if (await run(`st${id}`, () => api.post(`/risks/${id}/status`, { status: s }), t('risk.updated'))) { heat.reload(); list.reload() } }
  const ids = cell && heat.data ? new Set(heat.data.cells[cell.sev]?.[cell.b]?.risk_ids ?? []) : null

  return (
    <>
      <PageHeader title={t('nav.risks')} subtitle={t('risk.subtitle')} actions={can('analyst') && <Button variant="outline" loading={busy === 'refresh'} onClick={refresh}><RefreshCw className="h-4 w-4" />{t('risk.refresh')}</Button>} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,5fr)_minmax(0,8fr)]">
        <Card title={t('risk.heatmap')} subtitle={t('risk.heatSub')}>
          <Async state={heat} skeleton={<SkeletonBlock rows={4} h="h-14" />}>
            {(h) => (
              <div>
                <div className="grid grid-cols-[auto_repeat(3,minmax(0,1fr))] gap-1.5 text-xs">
                  <div />{h.likelihood_buckets.map((b) => <div key={b} className="pb-1 text-center font-medium text-muted">{td('lik', b)}</div>)}
                  {h.severities.map((s) => (
                    <div key={s} className="contents">
                      <div className="flex items-center pe-2 font-medium text-fg/80">{td('sev', s)}</div>
                      {h.likelihood_buckets.map((b) => {
                        const c = h.cells[s]?.[b]; const n = c?.count ?? 0; const sel = cell?.sev === s && cell.b === b
                        return (
                          <button key={b} disabled={!n} onClick={() => setCell(sel ? null : { sev: s, b })} aria-label={`${s} ${b} ${n}`}
                            className={cn('h-16 rounded-xl border text-center transition-[filter,border-color]', sel ? 'border-fg ring-2 ring-fg/20' : 'border-line/60', n ? 'cursor-pointer hover:brightness-110' : 'cursor-default')}
                            style={{ background: n ? `rgb(var(${SEV_BG[s]}) / ${Math.min(0.14 + n * 0.08, 0.42)})` : 'rgb(var(--fg) / 0.03)' }}>
                            <div className="num text-lg font-semibold text-fg">{n || ''}</div>
                            {n > 0 && c.known_impact_gbp > 0 && <div className="num text-[11px] text-fg/80">{gbp(c.known_impact_gbp)}</div>}
                          </button>
                        )
                      })}
                    </div>
                  ))}
                </div>
                <p className="mt-3 text-xs text-muted">{t('risk.axes')}, {h.bucket_definition}</p>
              </div>
            )}
          </Async>
        </Card>
        <Card title={t('risk.priority')} subtitle={ids ? t('risk.filtered') : undefined}
          action={<div className="flex flex-wrap gap-2"><Select value={status} onChange={setStatus} className="w-36"><option value="all">{t('risk.anyStatus')}</option>{['open', 'mitigating', 'accepted', 'resolved'].map((s) => <option key={s} value={s}>{td('rstatus', s)}</option>)}</Select>
            <Select value={cat} onChange={setCat} className="w-36"><option value="all">{t('risk.anyCat')}</option>{['leakage', 'churn', 'forecast', 'anomaly', 'data_quality', 'operations'].map((s) => <option key={s} value={s}>{td('rcat', s)}</option>)}</Select>
            <Select value={sevF} onChange={setSevF} className="w-32"><option value="all">{t('inc.allSev')}</option>{['critical', 'high', 'medium', 'low'].map((s) => <option key={s} value={s}>{td('sev', s)}</option>)}</Select></div>}>
          <Async state={list} skeleton={<SkeletonBlock rows={5} />}>
            {(d) => {
              const items = d.items.filter((r) => (status === 'all' || r.status === status) && (cat === 'all' || r.category === cat) && (sevF === 'all' || r.severity === sevF) && (!ids || ids.has(r.risk_id)))
              return items.length === 0 ? <EmptyState title={t('risk.empty')} /> : (
                <>
                  <div className="mb-3 grid grid-cols-3 gap-2"><Stat label={t('risk.total')} value={d.total} /><Stat label={t('risk.knownImpact')} value={gbp(d.known_impact_gbp)} /><Stat label={t('risk.showing')} value={items.length} /></div>
                  <Table maxHeight="max-h-[26rem]">
                    <thead className="sticky top-0 z-10 bg-card"><tr><th className="th">{t('risk.risk')}</th><th className="th">{t('inc.sev')}</th><th className="th">{t('risk.likelihood')}</th><th className="th text-end">{t('inc.impact')}</th><th className="th">{t('common.status')}</th></tr></thead>
                    <tbody className="divide-y divide-line/60">
                      {items.map((r) => (
                        <tr key={r.risk_id}>
                          <td className="td min-w-[12rem] max-w-[15rem] whitespace-normal"><div className="font-medium text-fg" dir="auto">{r.title}</div><div className="mt-0.5 text-xs text-muted">{td('rcat', r.category)}, {t('risk.confidence')} <span className="num">{plainPct(r.confidence * 100, 0)}</span></div></td>
                          <td className="td"><SevBadge sev={r.severity} /></td>
                          <td className="td"><div className="h-1.5 w-20 overflow-hidden rounded-full bg-surface"><div className="h-full rounded-full bg-primary" style={{ width: `${r.likelihood * 100}%` }} /></div><span className="num text-xs text-muted">{plainPct(r.likelihood * 100, 0)}</span></td>
                          <td className="td num text-end" title={r.impact_note ?? ''}>{r.impact_gbp !== null ? gbp(r.impact_gbp) : <span className="text-muted">{t('inc.notQuantified')}</span>}</td>
                          <td className="td">{can('manager') ? <Select value={r.status} onChange={(v) => setSt(r.risk_id, v)} className="w-[7.5rem]">{['open', 'mitigating', 'accepted', 'resolved'].map((s) => <option key={s} value={s}>{td('rstatus', s)}</option>)}</Select> : <Badge tone="slate">{td('rstatus', r.status)}</Badge>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                  <p className="mt-2 text-xs text-muted">{d.note}</p>
                </>
              )
            }}
          </Async>
        </Card>
      </div>
      <div className="mt-4"><Leakage /></div>
    </>
  )
}

interface Spike { stock_code?: string; description?: string; country?: string; customer_id?: string; cancelled_value: number; cancelled_lines: number; cancel_rate_pct: number | null; prior_cancel_rate_pct: number | null; spike: boolean | null; excess_over_prior_rate_gbp: number | null; reason: string | null }
interface Leak {
  window: { start: string; end: string; days: number }
  totals: { identified_gbp: number; components: Record<string, number>; excluded: { products_in_decline_revenue_lost_gbp: number; reason: string }; note: string }
  cancellations: { totals: { cancel_rate_pct: number; prior_cancel_rate_pct: number }; product: { top_by_value: Spike[]; spikes: Spike[] }; country: { top_by_value: Spike[]; spikes: Spike[] }; customer: { top_by_value: Spike[]; spikes: Spike[] } }
  discounts: { current: { lines: number; discount_value_gbp: number }; note: string }
  declining_products: { products_in_decline: number; top: { stock_code: string; description: string; revenue: number; prior_revenue: number; change_pct: number }[] }
  method: { spike_rule: string }
}

function Leakage() {
  const { t } = useI18n()
  const [dim, setDim] = useState<'product' | 'country' | 'customer'>('product')
  const st = useApi(() => api.get<Leak>('/leakage'), [])
  return (
    <Card title={t('leak.title')} subtitle={t('leak.sub')}>
      <Async state={st} skeleton={<SkeletonBlock rows={4} h="h-14" />}>
        {(d) => {
          const rows = d.cancellations[dim].spikes.length ? d.cancellations[dim].spikes : d.cancellations[dim].top_by_value
          const label = (s: Spike) => s.description?.toLowerCase() ?? s.country ?? (s.customer_id ? `${t('leak.customer')} ${s.customer_id}` : '')
          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
                <Stat label={t('leak.identified')} value={gbp(d.totals.identified_gbp)} sub={`${d.window.start} → ${d.window.end}`} tone="bad" />
                <Stat label={t('leak.cancelled')} value={gbp(d.totals.components.cancelled_value_gbp)} sub={`${plainPct(d.cancellations.totals.cancel_rate_pct, 2)} vs ${plainPct(d.cancellations.totals.prior_cancel_rate_pct, 2)}`} />
                <Stat label={t('leak.discounts')} value={gbp(d.totals.components.discount_lines_gbp)} sub={t('leak.lines', { n: d.discounts.current.lines })} />
                <Stat label={t('leak.badDebt')} value={gbp(d.totals.components.bad_debt_gbp)} />
                <Stat label={t('leak.decline')} value={num(d.declining_products.products_in_decline)} sub={t('leak.notLoss', { v: gbp(d.totals.excluded.products_in_decline_revenue_lost_gbp) })} />
              </div>
              <div className="grid gap-4 xl:grid-cols-[3fr_2fr]">
                <div>
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2"><h4 className="label !mb-0">{t('leak.spikes')}</h4><SegTabs value={dim} onChange={setDim} items={(['product', 'country', 'customer'] as const).map((x) => ({ id: x, label: t(`leak.by.${x}` as 'leak.title') }))} /></div>
                  <Table maxHeight="max-h-72"><thead className="sticky top-0 z-10 bg-card"><tr><th className="th">{t('leak.item')}</th><th className="th text-end">{t('leak.cancelled')}</th><th className="th text-end">{t('leak.rate')}</th><th className="th text-end">{t('leak.prior')}</th><th className="th" /></tr></thead>
                    <tbody className="divide-y divide-line/60">{rows.slice(0, 12).map((s, i) => <tr key={i}><td className="td max-w-[16rem] truncate capitalize" dir="auto" title={s.reason ?? ''}>{label(s)}</td><td className="td num text-end">{gbp(s.cancelled_value)}</td><td className="td num text-end">{s.cancel_rate_pct === null ? '-' : plainPct(s.cancel_rate_pct)}</td><td className="td num text-end text-slate-400">{s.prior_cancel_rate_pct === null ? '-' : plainPct(s.prior_cancel_rate_pct)}</td><td className="td">{s.spike && <Badge tone="red">{t('leak.spike')}</Badge>}</td></tr>)}</tbody></Table>
                  <p className="mt-2 text-xs text-muted">{d.method.spike_rule}</p>
                </div>
                <div>
                  <h4 className="label">{t('leak.declining')}</h4>
                  <ul className="space-y-2">{d.declining_products.top.slice(0, 6).map((p) => <li key={p.stock_code} className="flex items-center justify-between gap-2 text-xs"><span className="truncate capitalize text-fg/80" dir="auto">{p.description.toLowerCase()}</span><span className="num text-rose-400">{plainPct(p.change_pct, 0)}</span></li>)}</ul>
                  <p className="mt-3 text-xs text-muted">{d.totals.note}</p>
                </div>
              </div>
            </div>
          )
        }}
      </Async>
    </Card>
  )
}
