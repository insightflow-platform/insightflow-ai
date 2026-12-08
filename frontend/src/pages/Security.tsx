import { useMemo } from 'react'
import { Cell, Pie, PieChart } from 'recharts'
import { Check, Minus } from 'lucide-react'
import { api } from '../api'
import { Async, SkeletonBlock, Stat } from '../components/bits'
import { BarList, C, ChartBox, LegendDots } from '../components/charts'
import { Badge, Card, PageHeader, Table } from '../components/legacy'
import { EmptyState } from '../components/ui/empty-state'
import { useI18n } from '../context'
import { dateTime, num, plainPct } from '../format'
import { useApi } from '../hooks'
import type { AuditResponse } from '../types'

const STATUS_COLOR: Record<string, string> = { ok: C.green, blocked: C.rose, error: C.amber, timeout: C.purple, retry_limit: C.cyan }
const MATRIX: { cap: string; role: 'viewer' | 'analyst' | 'manager' | 'admin' }[] = [
  { cap: 'sec.cap.read', role: 'viewer' }, { cap: 'sec.cap.simulate', role: 'analyst' }, { cap: 'sec.cap.decide', role: 'manager' }, { cap: 'sec.cap.admin', role: 'admin' },
]
const ROLES = ['viewer', 'analyst', 'manager', 'admin'] as const

export default function Security() {
  const { t, td } = useI18n()
  const st = useApi(() => api.get<AuditResponse>('/audit', { limit: 500 }), [])
  const blocked = useMemo(() => (st.data?.items ?? []).filter((i) => i.status === 'blocked'), [st.data])
  const reasons = useMemo(() => {
    const m = new Map<string, number>()
    blocked.forEach((b) => { const r = (b as unknown as { block_reason: string | null }).block_reason ?? 'unknown'; m.set(r, (m.get(r) ?? 0) + 1) })
    return Array.from(m, ([label, value]) => ({ label, value, color: C.rose })).sort((a, b) => b.value - a.value).slice(0, 8)
  }, [blocked])
  return (
    <>
      <PageHeader title={t('nav.security')} subtitle={t('sec.subtitle')} />
      <Async state={st} skeleton={<SkeletonBlock rows={3} h="h-32" />}>
        {(d) => {
          const total = Object.values(d.stats).reduce((a, b) => a + b, 0)
          const pie = Object.entries(d.stats).map(([k, v]) => ({ name: k, value: v }))
          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat label={t('sec.total')} value={num(total)} sub={t('sec.sinceStart')} />
                <Stat label={t('sec.blocked')} value={num(d.stats.blocked ?? 0)} tone="bad" sub={plainPct(total ? ((d.stats.blocked ?? 0) / total) * 100 : 0)} />
                <Stat label={t('sec.allowed')} value={num(d.stats.ok ?? 0)} tone="ok" />
                <Stat label={t('sec.failedExec')} value={num((d.stats.error ?? 0) + (d.stats.timeout ?? 0) + (d.stats.retry_limit ?? 0))} tone="warn" />
              </div>
              <div className="grid gap-4 lg:grid-cols-2">
                <Card title={t('sec.guard')} subtitle={t('sec.guardSub')}>
                  <ChartBox height={170}><PieChart><Pie data={pie} dataKey="value" nameKey="name" innerRadius="55%" outerRadius="90%" stroke="none">{pie.map((p) => <Cell key={p.name} fill={STATUS_COLOR[p.name] ?? C.slate} />)}</Pie></PieChart></ChartBox>
                  <LegendDots items={pie.map((p) => ({ label: td('astat', p.name), color: STATUS_COLOR[p.name] ?? C.slate, value: num(p.value) }))} />
                </Card>
                <Card title={t('sec.reasons')}>{reasons.length ? <BarList items={reasons} format={(v) => String(v)} /> : <EmptyState title={t('common.noData')} />}</Card>
                <Card className="lg:col-span-2" title={t('sec.roles')} subtitle={t('sec.rolesSub')}>
                  <Table><thead><tr><th className="th">{t('sec.capability')}</th>{ROLES.map((r) => <th key={r} className="th text-center">{td('role', r)}</th>)}</tr></thead>
                    <tbody className="divide-y divide-line/60">{MATRIX.map((m) => <tr key={m.cap}><td className="td text-xs">{t(m.cap as 'sec.cap.read')}</td>{ROLES.map((r) => <td key={r} className="td text-center">{ROLES.indexOf(r) >= ROLES.indexOf(m.role) ? <Check className="mx-auto h-4 w-4 text-ok" /> : <Minus className="mx-auto h-4 w-4 text-muted" />}</td>)}</tr>)}</tbody></Table>
                </Card>
              </div>
              <Card title={t('sec.blockedAttempts')} subtitle={t('sec.blockedSub')}>
                {blocked.length === 0 ? <EmptyState title={t('sec.noBlocked')} /> : (
                  <Table maxHeight="max-h-80"><thead className="sticky top-0 bg-card"><tr><th className="th">{t('audit.time')}</th><th className="th">{t('sec.user')}</th><th className="th">{t('audit.channel')}</th><th className="th">{t('sec.reason')}</th><th className="th">SQL</th></tr></thead>
                    <tbody className="divide-y divide-line/60">{blocked.slice(0, 40).map((b) => { const x = b as unknown as { audit_id: number; block_reason: string | null; user_id: string | null; sql_text: string | null; channel: string; created_at: string }; return (
                      <tr key={x.audit_id}><td className="td num whitespace-nowrap text-slate-400">{dateTime(x.created_at)}</td><td className="td">{x.user_id ?? '-'}</td><td className="td"><Badge tone="slate">{x.channel}</Badge></td><td className="td"><Badge tone="red">{x.block_reason ?? '-'}</Badge></td><td className="td max-w-[22rem] truncate font-mono text-[11px] text-slate-400" dir="ltr" title={x.sql_text ?? ''}>{x.sql_text ?? '-'}</td></tr>) })}</tbody></Table>
                )}
              </Card>
            </div>
          )
        }}
      </Async>
    </>
  )
}
