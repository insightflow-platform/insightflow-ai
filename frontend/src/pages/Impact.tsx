import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, XAxis, YAxis } from 'recharts'
import { Play } from 'lucide-react'
import { api } from '../api'
import { Async, Callout, SimBadge, SkeletonBlock, Stat } from '../components/bits'
import { axisProps, C, ChartBox, LegendDots, tip } from '../components/charts'
import { Badge, Card, PageHeader } from '../components/legacy'
import { Button } from '../components/ui/button'
import { EmptyState } from '../components/ui/empty-state'
import { useAuth, useI18n } from '../context'
import { gbp, num, ratioPct } from '../format'
import { useApi } from '../hooks'
import { LoopDialog } from './Incidents'

interface Outcome { outcome_id: number; incident_id: number; as_of: string; metric: string; baseline: number; expected: number; actual: number; control_actual: number | null; unit: string; simulated: boolean; explanation: string; details: Record<string, unknown>; incident_title: string; incident_type: string }
const fmt = (unit: string, v: number | null) => (v === null ? '-' : unit === 'GBP' ? gbp(v, 2) : unit === 'share' ? ratioPct(v, 1) : num(v, 2))

export default function Impact() {
  const { t, td } = useI18n()
  const { can } = useAuth()
  const [loop, setLoop] = useState(false)
  const st = useApi(() => api.get<{ total: number; items: Outcome[]; note: string }>('/outcomes', { limit: 100 }), [])
  return (
    <>
      <PageHeader title={t('nav.impact')} subtitle={t('imp.subtitle')} actions={can('manager') && <Button variant="primary" onClick={() => setLoop(true)}><Play className="h-4 w-4" />{t('inc.runLoop')}</Button>} />
      <Async state={st} skeleton={<SkeletonBlock rows={3} h="h-56" />}>
        {(d) => d.items.length === 0 ? <EmptyState title={t('imp.empty')} hint={t('imp.emptyHint')} /> : (
          <div className="space-y-4">
            <Callout tone="purple" icon={<SimBadge />}>{d.note}</Callout>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4"><Stat label={t('imp.outcomes')} value={d.total} /><Stat label={t('imp.incidents')} value={new Set(d.items.map((o) => o.incident_id)).size} /><Stat label={t('imp.asOf')} value={Array.from(new Set(d.items.map((o) => o.as_of)))[0]} /><Stat label={t('imp.label')} value={t('flag.simulated')} tone="warn" /></div>
            <div className="grid gap-4 xl:grid-cols-2">
              {d.items.map((o) => {
                const rows = [{ name: t('imp.baseline'), v: o.baseline, c: C.slate }, { name: t('imp.expected'), v: o.expected, c: C.purple }, { name: t('imp.actual'), v: o.actual, c: C.cyan }, ...(o.control_actual !== null ? [{ name: t('imp.control'), v: o.control_actual, c: C.blue }] : [])]
                const reading = typeof o.details.reading === 'string' ? o.details.reading : null
                return (
                  <Card key={o.outcome_id} title={<span className="flex flex-wrap items-center gap-2"><span className="num">{o.metric}</span><SimBadge /></span>} subtitle={<span dir="auto">{o.incident_title}</span>} action={<Badge tone="blue">{td('itype', o.incident_type)}</Badge>}>
                    <LegendDots items={rows.map((r) => ({ label: r.name, color: r.c, value: fmt(o.unit, r.v) }))} />
                    <ChartBox height={170}>
                      <BarChart data={rows} margin={{ left: 0, right: 8, top: 10 }}>
                        <CartesianGrid stroke={C.grid} vertical={false} /><XAxis dataKey="name" {...axisProps} /><YAxis tickFormatter={(v: number) => (o.unit === 'share' ? `${(v * 100).toFixed(0)}%` : String(Math.round(v)))} {...axisProps} width={44} />
                        {tip((v) => fmt(o.unit, v))}
                        <Bar dataKey="v" name={o.metric} radius={[6, 6, 0, 0]}>{rows.map((r, i) => <Cell key={i} fill={r.c} />)}</Bar>
                      </BarChart>
                    </ChartBox>
                    <p className="mt-2 text-xs text-slate-400">{o.explanation}</p>
                    {reading && <p className="mt-2 rounded-lg bg-surface/50 p-2 text-xs text-slate-300">{reading}</p>}
                  </Card>
                )
              })}
            </div>
          </div>
        )}
      </Async>
      <LoopDialog open={loop} onClose={() => setLoop(false)} onDone={st.reload} />
    </>
  )
}
