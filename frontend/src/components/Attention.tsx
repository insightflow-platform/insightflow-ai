import { Link } from 'react-router-dom'
import { AlertOctagon, ArrowRight, Radar, ShieldCheck, Siren, Wrench } from 'lucide-react'
import { api } from '../api'
import { useI18n } from '../context'
import { dateShort, gbp, num } from '../format'
import { useApi } from '../hooks'
import { Async, SevBadge, SimBadge, SkeletonBlock } from './bits'
import { Badge, Card } from './legacy'
import { StatusDot } from './ui/status-dot'

interface Summary {
  as_of: string; headline: string[]
  forecast: { available: boolean; horizon_days: number; total_predicted: number; total_lower: number; total_upper: number }
  leakage: { identified_gbp: number }
  risks: { open_by_severity: Record<string, number>; top: { risk_id: number; title: string; severity: string; impact_gbp: number | null }[] }
  pending_approvals: { count: number; items: { approval_id: number; incident_title: string; strategy_title: string; hours_left: number | null; escalated: boolean }[] }
  open_incidents: { by_status: Record<string, number>; recent: { incident_id: number; title: string; severity: string; status: string }[] }
  outcomes: { items: unknown[]; simulated: boolean }
}
interface Svc { service: string; status: string; detail: string }

function Col({ icon, title, to, count, children }: { icon: React.ReactNode; title: string; to: string; count: number; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col rounded-2xl bg-surface/40 p-4">
      <div className="mb-3 flex items-center gap-2 text-[13px] font-medium text-muted">{icon}<span className="truncate">{title}</span></div>
      <div className="num mb-3 text-[28px] font-semibold leading-none tracking-[-0.03em] text-fg">{count}</div>
      <div className="flex-1 space-y-2.5">{children}</div>
      <Link to={to} className="mt-4 inline-flex items-center gap-1 self-start rounded-full text-xs font-medium text-primary hover:underline">{title} <ArrowRight className="h-3 w-3 rtl:rotate-180" /></Link>
    </div>
  )
}

export function Attention() {
  const { t } = useI18n()
  const sum = useApi(() => api.get<Summary>('/executive/summary'), [])
  const svc = useApi(() => api.get<{ services: Svc[] }>('/health/services'), [])
  return (
    <Card title={t('att.title')} subtitle={sum.data ? t('att.sub', { d: dateShort(sum.data.as_of) }) : undefined} className="mb-4">
      <Async state={sum} skeleton={<div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">{Array.from({ length: 4 }, (_, i) => <SkeletonBlock key={i} rows={1} h="h-32" />)}</div>}>
        {(d) => {
          const failing = (svc.data?.services ?? []).filter((s) => s.status === 'down' || s.status === 'degraded')
          const gray = (svc.data?.services ?? []).filter((s) => s.status === 'unconfigured').length
          const openInc = d.open_incidents.recent.filter((i) => !['resolved', 'rejected'].includes(i.status))
          const incCount = Object.entries(d.open_incidents.by_status).filter(([k]) => !['resolved', 'rejected'].includes(k)).reduce((a, [, v]) => a + v, 0)
          const riskCount = Object.entries(d.risks.open_by_severity).reduce((a, [, v]) => a + v, 0)
          return (
            <div className="space-y-4">
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                <Col icon={<ShieldCheck className="h-3.5 w-3.5" />} title={t('nav.approvals')} to="/app/approvals" count={d.pending_approvals.count}>
                  {d.pending_approvals.items.length === 0 && <p className="text-xs text-muted">{t('att.noneApprovals')}</p>}
                  {d.pending_approvals.items.slice(0, 3).map((a) => <div key={a.approval_id} className="text-xs"><div className="line-clamp-2 text-fg" dir="auto">{a.strategy_title}</div><div className="text-muted">{a.hours_left !== null && t('appr.hoursLeft', { h: Math.round(a.hours_left) })}{a.escalated && ', ' + t('appr.escalated')}</div></div>)}
                </Col>
                <Col icon={<Siren className="h-3.5 w-3.5" />} title={t('nav.incidents')} to="/app/incidents" count={incCount}>
                  {openInc.length === 0 && <p className="text-xs text-muted">{t('att.noneIncidents')}</p>}
                  {openInc.slice(0, 3).map((i) => <div key={i.incident_id} className="flex items-start gap-2 text-xs"><SevBadge sev={i.severity} /><span className="line-clamp-2 text-fg/80" dir="auto">{i.title}</span></div>)}
                </Col>
                <Col icon={<Radar className="h-3.5 w-3.5" />} title={t('nav.risks')} to="/app/risks" count={riskCount}>
                  {d.risks.top.slice(0, 3).map((r) => <div key={r.risk_id} className="flex items-start gap-2 text-xs"><SevBadge sev={r.severity} /><span className="line-clamp-2 text-fg/80" dir="auto">{r.title}</span></div>)}
                </Col>
                <Col icon={<Wrench className="h-3.5 w-3.5" />} title={t('nav.health')} to="/app/health" count={failing.length}>
                  {failing.length === 0 && <div className="space-y-1 text-xs"><p className="flex items-center gap-2 text-fg/80"><StatusDot status="green" />{t('att.allUp')}</p>{gray > 0 && <p className="text-muted">{t('att.unconfigured', { n: gray })}</p>}</div>}
                  {failing.map((s) => <div key={s.service} className="flex items-center gap-2 text-xs"><StatusDot status={s.status === 'down' ? 'red' : 'amber'} pulse /><span className="font-medium capitalize text-fg">{s.service}</span><span className="truncate text-muted">{s.detail}</span></div>)}
                  {failing.length > 0 && gray > 0 && <p className="text-xs text-muted">{t('att.unconfigured', { n: gray })}</p>}
                </Col>
              </div>
              <div className="grid gap-px overflow-hidden rounded-2xl border border-line/70 bg-line/70 md:grid-cols-3">
                <div className="bg-card/80 p-4"><div className="label">{t('att.forecast')}</div>{d.forecast.available ? <><div className="num text-xl font-semibold tracking-[-0.02em] text-fg">{gbp(d.forecast.total_predicted)}</div><div className="num text-xs text-muted">80%: {gbp(d.forecast.total_lower)} - {gbp(d.forecast.total_upper)}, {t('pred.days', { n: d.forecast.horizon_days })}</div></> : <span className="text-xs text-muted">{t('err.notAvailable')}</span>}</div>
                <div className="bg-card/80 p-4"><div className="label">{t('att.leakage')}</div><div className="num text-xl font-semibold tracking-[-0.02em] text-rose-300">{gbp(d.leakage.identified_gbp)}</div><div className="text-xs text-muted">{t('att.leakageSub')}</div></div>
                <div className="bg-card/80 p-4"><div className="label flex items-center gap-2">{t('att.outcomes')}<SimBadge /></div><div className="num text-xl font-semibold tracking-[-0.02em] text-fg">{num(d.outcomes.items.length)}</div><div className="text-xs text-muted">{t('att.outcomesSub')}</div></div>
              </div>
              {d.headline.length > 0 && <ul className="flex flex-col gap-1.5 text-xs text-muted">{d.headline.slice(0, 4).map((h, i) => <li key={i} className="flex gap-2"><AlertOctagon className="mt-0.5 h-3 w-3 shrink-0 text-muted" />{h}</li>)}</ul>}
            </div>
          )
        }}
      </Async>
    </Card>
  )
}
export { Badge }
