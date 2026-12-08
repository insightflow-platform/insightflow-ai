import { useState } from 'react'
import { Area, AreaChart, CartesianGrid, XAxis, YAxis } from 'recharts'
import { RefreshCw, RotateCcw, Zap } from 'lucide-react'
import { api } from '../api'
import { Async, Callout, InjBadge, Pager, SevBadge, SkeletonBlock, Stat, useAction } from '../components/bits'
import { axisProps, BarList, C, ChartBox } from '../components/charts'
import { Badge, Card, PageHeader, Select, Table, Tabs as SegTabs, type Tone } from '../components/legacy'
import { Button } from '../components/ui/button'
import { EmptyState } from '../components/ui/empty-state'
import { StatusDot, type Status } from '../components/ui/status-dot'
import { useAuth, useI18n } from '../context'
import { dateTime, num, plainPct, shortDay } from '../format'
import { useApi } from '../hooks'

interface Svc { service: string; status: string; latency_ms: number | null; detail: string; configured: boolean; circuit: string }
interface Metrics { window_days: number; total_events: number; total_occurrences: number; recovered: number; unresolved: number; recovery_success_rate: number | null; mttd_s: number | null; mttr_s: number | null; retry_success_rate: number | null; dlq_size: number; availability: Record<string, { checks: number; availability: number }>; trend_by_day: { day: string; events: number; recovered: number }[]; by_category: { category: string; events: number }[] }
interface Circuit { service: string; state: string; failure_count: number; failure_threshold: number; cooldown_s: number; retry_in_s: number | null; last_error: string | null }
interface ErrEv { error_id: string; correlation_id: string; created_at: string; source: string; service: string; operation: string | null; category: string; severity: string; retryable: boolean; message: string; occurrences: number; status: string; injected: boolean }
interface Dlq { dlq_id: number; service: string; operation: string | null; error_code: string | null; status: string; attempts: number; created_at: string; can_retry: boolean; injected: boolean }
interface FaultRun { scenario: string; description: string; injected: boolean; attempts: number; ok: boolean; reason?: string; classification: { code: string; retryable: boolean }; dlq_id?: number; error_id?: string; at?: string }

export const STATUS_MAP: Record<string, Status> = { healthy: 'green', degraded: 'amber', down: 'red', unconfigured: 'gray' }
const CIRC_TONE: Record<string, Tone> = { CLOSED: 'green', HALF_OPEN: 'amber', OPEN: 'red' }
const dur = (s: number | null) => (s === null ? '-' : s < 90 ? `${s.toFixed(0)} s` : `${(s / 60).toFixed(1)} min`)

export default function Health() {
  const { t, td } = useI18n()
  const { can } = useAuth()
  const [fresh, setFresh] = useState(0)
  const svc = useApi(() => api.get<{ checked_at: string; services: Svc[]; summary: Record<string, number> }>('/health/services', { refresh: fresh > 0 }), [fresh])
  return (
    <>
      <PageHeader title={t('nav.health')} subtitle={t('hl.subtitle')} actions={<Button variant="outline" loading={svc.loading && !!svc.data} onClick={() => setFresh(fresh + 1)}><RefreshCw className="h-4 w-4" />{t('hl.recheck')}</Button>} />
      <Card title={t('hl.services')} subtitle={svc.data ? `${t('hl.checked')} ${dateTime(svc.data.checked_at)}` : undefined} action={svc.data && <div className="flex gap-1.5 text-xs">{Object.entries(svc.data.summary).map(([k, v]) => <Badge key={k} tone={k === 'healthy' ? 'green' : k === 'down' ? 'red' : k === 'degraded' ? 'amber' : 'slate'}>{v} {td('hstatus', k)}</Badge>)}</div>}>
        <Async state={svc} skeleton={<div className="grid grid-cols-2 gap-3 md:grid-cols-4">{Array.from({ length: 8 }, (_, i) => <SkeletonBlock key={i} rows={1} h="h-20" />)}</div>}>
          {(d) => (
            <>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                {d.services.map((s) => (
                  <div key={s.service} className="rounded-2xl bg-surface/40 p-4">
                    <div className="flex items-center justify-between gap-2"><span className="flex items-center gap-2 text-sm font-medium capitalize text-fg"><StatusDot status={STATUS_MAP[s.status] ?? 'gray'} pulse={s.status === 'down'} label={s.status} />{s.service}</span><Badge tone={CIRC_TONE[s.circuit] ?? 'slate'} className="capitalize">{s.circuit.toLowerCase().replace('_', ' ')}</Badge></div>
                    <div className="mt-1.5 text-xs text-slate-400">{td('hstatus', s.status)}{s.latency_ms !== null && <span className="num">, {s.latency_ms} ms</span>}</div>
                    <div className="mt-0.5 truncate text-[11px] text-muted" title={s.detail}>{s.detail}</div>
                  </div>
                ))}
              </div>
              <p className="mt-3 text-[11px] text-muted">{t('hl.grayNote')}</p>
            </>
          )}
        </Async>
      </Card>
      {can('manager') ? <ManagerPanels /> : <div className="mt-4"><Callout tone="amber">{t('hl.needManager')}</Callout></div>}
    </>
  )
}

function ManagerPanels() {
  const { t, td } = useI18n()
  const { can } = useAuth()
  const [days, setDays] = useState('7')
  const [inj, setInj] = useState(false)
  const m = useApi(() => api.get<Metrics>('/reliability/metrics', { days: Number(days), include_injected: inj }), [days, inj])
  const circ = useApi(() => api.get<{ circuits: Circuit[] }>('/circuits'), [])
  const { busy, run } = useAction()
  return (
    <div className="mt-4 space-y-4">
      <Card title={t('hl.metrics')} action={<div className="flex items-center gap-2"><label className="flex items-center gap-1.5 text-xs text-slate-400"><input type="checkbox" checked={inj} onChange={(e) => setInj(e.target.checked)} />{t('hl.incInjected')}</label><SegTabs value={days} onChange={setDays} items={[{ id: '7', label: t('hl.d7') }, { id: '30', label: t('hl.d30') }]} /></div>}>
        <Async state={m} skeleton={<SkeletonBlock rows={2} h="h-24" />}>
          {(d) => (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
                <Stat label={t('hl.events')} value={num(d.total_events)} sub={t('hl.occ', { n: d.total_occurrences })} />
                <Stat label={t('hl.recoveryRate')} value={d.recovery_success_rate === null ? '-' : plainPct(d.recovery_success_rate * 100, 0)} tone={d.unresolved ? 'warn' : 'ok'} sub={t('hl.unresolved', { n: d.unresolved })} />
                <Stat label="MTTD" value={dur(d.mttd_s)} /><Stat label="MTTR" value={dur(d.mttr_s)} />
                <Stat label={t('hl.retryRate')} value={d.retry_success_rate === null ? '-' : plainPct(d.retry_success_rate * 100, 0)} />
                <Stat label={t('hl.dlq')} value={d.dlq_size} tone={d.dlq_size ? 'warn' : 'ok'} />
              </div>
              <div className="grid gap-4 lg:grid-cols-3">
                <div><h4 className="label">{t('hl.availability')}</h4><BarList items={Object.entries(d.availability).map(([k, v]) => ({ label: k, value: v.availability * 100, color: v.availability >= 0.99 ? C.green : v.availability >= 0.9 ? C.amber : C.rose }))} format={(v) => plainPct(v, 1)} /></div>
                <div><h4 className="label">{t('hl.byCategory')}</h4>{d.by_category.length ? <BarList items={d.by_category.map((c) => ({ label: td('ecat', c.category), value: c.events, color: C.purple }))} format={(v) => String(v)} /> : <p className="text-xs text-muted">{t('common.noData')}</p>}</div>
                <div><h4 className="label">{t('hl.trend')}</h4>{d.trend_by_day.length ? <ChartBox height={130}><AreaChart data={d.trend_by_day}><CartesianGrid stroke={C.grid} vertical={false} /><XAxis dataKey="day" tickFormatter={shortDay} {...axisProps} /><YAxis allowDecimals={false} {...axisProps} width={24} /><Area dataKey="events" stroke={C.rose} fill={C.rose} fillOpacity={0.2} /><Area dataKey="recovered" stroke={C.green} fill={C.green} fillOpacity={0.2} /></AreaChart></ChartBox> : <p className="text-xs text-muted">{t('common.noData')}</p>}</div>
              </div>
            </div>
          )}
        </Async>
      </Card>
      <Card title={t('hl.circuits')} subtitle={t('hl.circuitsSub')}>
        <Async state={circ} skeleton={<SkeletonBlock rows={3} />}>
          {(d) => (
            <Table><thead className="bg-card"><tr><th className="th">{t('hl.service')}</th><th className="th">{t('hl.state')}</th><th className="th text-end">{t('hl.failures')}</th><th className="th text-end">{t('hl.cooldown')}</th><th className="th">{t('hl.lastError')}</th><th className="th" /></tr></thead>
              <tbody className="divide-y divide-line/60">{d.circuits.map((c) => (
                <tr key={c.service}><td className="td font-medium capitalize">{c.service}</td><td className="td"><Badge tone={CIRC_TONE[c.state] ?? 'slate'} className="capitalize">{c.state.toLowerCase().replace('_', ' ')}</Badge></td>
                  <td className="td num text-end">{c.failure_count}/{c.failure_threshold}</td><td className="td num text-end">{c.cooldown_s}s{c.retry_in_s !== null && ` (${Math.ceil(c.retry_in_s)}s)`}</td><td className="td max-w-[16rem] truncate text-slate-400" title={c.last_error ?? ''}>{c.last_error ?? '-'}</td>
                  <td className="td text-end">{can('admin') && <Button size="sm" variant="outline" disabled={c.state === 'CLOSED' && c.failure_count === 0} loading={busy === c.service} onClick={async () => { if (await run(c.service, () => api.post(`/circuits/${c.service}/reset`), t('hl.reset'))) circ.reload() }}><RotateCcw className="h-3.5 w-3.5" />{t('hl.resetBtn')}</Button>}</td></tr>
              ))}</tbody></Table>
          )}
        </Async>
      </Card>
      <ErrorTimeline />
      <DlqCard />
      {can('manager') && <FaultResults />}
      {can('admin') && <FaultCard />}
    </div>
  )
}

function ErrorTimeline() {
  const { t, td } = useI18n()
  const [cat, setCat] = useState('all'); const [off, setOff] = useState(0); const [inj, setInj] = useState('all')
  const st = useApi(() => api.get<{ items: ErrEv[] }>('/errors', { limit: 15, offset: off, category: cat === 'all' ? undefined : cat }), [cat, off])
  const cats = ['db_connectivity', 'sql_security', 'api_auth', 'rate_limit', 'timeout', 'invalid_ai_output', 'ml_inference', 'webhook', 'workflow', 'frontend', 'backend', 'unknown']
  return (
    <Card title={t('hl.errors')} action={<div className="flex gap-2"><Select value={inj} onChange={setInj} className="w-32"><option value="all">{t('common.all')}</option><option value="real">{t('hl.realOnly')}</option><option value="inj">{t('flag.injected')}</option></Select><Select value={cat} onChange={(v) => { setCat(v); setOff(0) }} className="w-44"><option value="all">{t('hl.allCats')}</option>{cats.map((c) => <option key={c} value={c}>{td('ecat', c)}</option>)}</Select></div>}>
      <Async state={st} skeleton={<SkeletonBlock rows={4} h="h-12" />}>
        {(d) => {
          const items = d.items.filter((e) => inj === 'all' || (inj === 'inj') === e.injected)
          return items.length === 0 ? <EmptyState title={t('hl.noErrors')} /> : (
            <>
              <ol className="relative space-y-3 border-s border-line ps-5">
                {items.map((e) => (
                  <li key={e.error_id} className="relative text-sm">
                    <span className={`absolute -start-[25px] top-1.5 h-2.5 w-2.5 rounded-full ${e.severity === 'critical' || e.severity === 'high' ? 'bg-rose-400' : e.severity === 'medium' ? 'bg-amber-400' : 'bg-slate-400'}`} />
                    <div className="flex flex-wrap items-center gap-2"><Badge tone="purple">{td('ecat', e.category)}</Badge><SevBadge sev={e.severity} /><span className="text-xs capitalize text-slate-400">{e.service}{e.operation ? `, ${e.operation}` : ''}</span>{e.injected && <InjBadge />}{e.occurrences > 1 && <Badge tone="slate">×{e.occurrences}</Badge>}<Badge tone={e.status === 'open' ? 'amber' : 'green'}>{e.status}</Badge><span className="num ms-auto text-xs text-muted">{dateTime(e.created_at)}</span></div>
                    <div className="mt-1 truncate text-xs text-slate-400" title={e.message}>{e.message}</div>
                  </li>
                ))}
              </ol>
              <Pager offset={off} limit={15} count={d.items.length} onChange={setOff} />
            </>
          )
        }}
      </Async>
    </Card>
  )
}

function DlqCard() {
  const { t } = useI18n()
  const { can } = useAuth()
  const { busy, run } = useAction()
  const [status, setStatus] = useState('pending')
  const st = useApi(() => api.get<{ items: Dlq[]; pending: number }>('/dlq', { status: status === 'all' ? undefined : status, limit: 20 }), [status])
  const act = async (id: number, a: 'retry' | 'resolve' | 'archive') => { if (await run(`${a}${id}`, () => api.post(`/dlq/${id}/${a}`, a === 'retry' ? undefined : {}), t(`hl.dlq.${a}` as 'hl.dlq'))) st.reload() }
  return (
    <Card title={t('hl.dlqTitle')} subtitle={t('hl.dlqSub')} action={<Select value={status} onChange={setStatus} className="w-36">{['pending', 'retried', 'resolved', 'archived', 'all'].map((s) => <option key={s} value={s}>{s === 'all' ? t('common.all') : s}</option>)}</Select>}>
      <Async state={st} skeleton={<SkeletonBlock rows={3} />}>
        {(d) => d.items.length === 0 ? <EmptyState title={t('hl.dlqEmpty')} hint={t('hl.dlqEmptyHint')} /> : (
          <Table><thead className="bg-card"><tr><th className="th">#</th><th className="th">{t('hl.service')}</th><th className="th">{t('hl.category')}</th><th className="th">{t('common.status')}</th><th className="th text-end">{t('hl.attemptsCol')}</th><th className="th">{t('common.date')}</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/60">{d.items.map((i) => (
              <tr key={i.dlq_id}><td className="td num text-muted">{i.dlq_id}</td><td className="td"><span className="capitalize">{i.service}</span>{i.injected && <span className="ms-2"><InjBadge /></span>}<div className="text-[11px] text-muted">{i.operation}</div></td><td className="td">{i.error_code ?? '-'}</td><td className="td"><Badge tone={i.status === 'pending' ? 'amber' : 'slate'}>{i.status}</Badge></td><td className="td num text-end">{i.attempts}</td><td className="td num text-slate-400">{dateTime(i.created_at)}</td>
                <td className="td"><div className="flex justify-end gap-1.5">{can('admin') && i.status === 'pending' && <><Button size="sm" variant="outline" disabled={!i.can_retry} loading={busy === `retry${i.dlq_id}`} onClick={() => act(i.dlq_id, 'retry')}>{t('hl.retry')}</Button><Button size="sm" variant="ghost" loading={busy === `resolve${i.dlq_id}`} onClick={() => act(i.dlq_id, 'resolve')}>{t('hl.resolve')}</Button><Button size="sm" variant="ghost" loading={busy === `archive${i.dlq_id}`} onClick={() => act(i.dlq_id, 'archive')}>{t('hl.archive')}</Button></>}</div></td></tr>
            ))}</tbody></Table>
        )}
      </Async>
    </Card>
  )
}

function FaultCard() {
  const { t } = useI18n()
  const { busy, run } = useAction()
  const st = useApi(() => api.get<{ scenarios: Record<string, string> }>('/reliability/fault-injection'), [])
  const [runs, setRuns] = useState<Record<string, FaultRun>>({})
  const go = async (name: string) => {
    const r = await run(name, () => api.post<FaultRun>(`/reliability/fault-injection/${name}`, undefined, undefined, { timeoutMs: 90000 }), t('hl.injectedDone'))
    if (r) setRuns((x) => ({ ...x, [name]: { ...r, at: new Date().toISOString() } }))
  }
  return (
    <Card title={<span className="flex items-center gap-2">{t('hl.fault')} <InjBadge /></span>} subtitle={t('hl.faultSub')}>
      <Async state={st} skeleton={<SkeletonBlock rows={4} h="h-9" />}>
        {(d) => (
          <>
            <Table><thead className="bg-card"><tr><th className="th">{t('hl.scenario')}</th><th className="th">{t('hl.expected')}</th><th className="th">{t('hl.lastRun')}</th><th className="th" /></tr></thead>
              <tbody className="divide-y divide-line/60">{Object.entries(d.scenarios).map(([k, desc]) => { const r = runs[k]; return (
                <tr key={k}><td className="td font-mono text-xs">{k}</td><td className="td max-w-[20rem] text-slate-400">{desc}</td>
                  <td className="td text-xs">{r ? <span className="flex flex-wrap items-center gap-1.5"><InjBadge /><Badge tone={r.ok ? 'green' : 'amber'}>{r.ok ? t('hl.recovered') : r.reason ?? t('hl.exhausted')}</Badge><span className="text-slate-400">{r.classification.code}, {t('hl.attempts', { n: r.attempts })}</span></span> : <span className="text-muted">{t('hl.notRun')}</span>}</td>
                  <td className="td text-end"><Button size="sm" variant="outline" loading={busy === k} onClick={() => go(k)}><Zap className="h-3.5 w-3.5" />{t('hl.inject')}</Button></td></tr>) })}</tbody></Table>
            <p className="mt-2 text-[11px] text-muted">{t('hl.faultNote')}</p>
          </>
        )}
      </Async>
    </Card>
  )
}

interface FaultDoc { generated_at: string; totals: { scenarios: number; pass: number; fail: number; skipped: number }; note?: string; scenarios: { id: string; scenario: string; status: string; expected: string; actual: string; attempts: number | null; duration_s: number | null; reason: string | null }[] }

function FaultResults() {
  const { t } = useI18n()
  const st = useApi(() => api.get<FaultDoc>('/reliability/fault-injection/results'), [])
  return (
    <Card title={<span className="flex items-center gap-2">{t('hl.results')} <InjBadge /></span>} subtitle={t('hl.resultsSub')}>
      <Async state={st} skeleton={<SkeletonBlock rows={4} h="h-9" />}>
        {(d) => (
          <>
            <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
              <Badge tone="green">{d.totals.pass}/{d.totals.scenarios} {t('hl.pass')}</Badge>
              {d.totals.fail > 0 && <Badge tone="red">{d.totals.fail} {t('hl.fail')}</Badge>}
              {d.totals.skipped > 0 && <Badge tone="amber">{d.totals.skipped} {t('hl.skipped')}</Badge>}
              <span className="text-muted">{t('hl.generated')}: <span className="num">{dateTime(d.generated_at)}</span></span>
            </div>
            <Table><thead className="bg-card"><tr><th className="th">ID</th><th className="th">{t('hl.scenario')}</th><th className="th">{t('common.status')}</th><th className="th">{t('hl.actualCol')}</th><th className="th">{t('hl.duration')}</th></tr></thead>
              <tbody className="divide-y divide-line/60">{d.scenarios.map((x) => (
                <tr key={x.id} title={x.expected}><td className="td font-mono text-xs">{x.id}</td><td className="td">{x.scenario}</td>
                  <td className="td"><Badge tone={x.status === 'pass' ? 'green' : x.status === 'fail' ? 'red' : 'amber'}>{x.status}</Badge></td>
                  <td className="td max-w-[32rem] text-xs text-slate-400">{x.actual}</td>
                  <td className="td num text-xs">{x.duration_s !== null ? `${x.duration_s}s` : '-'}</td></tr>))}</tbody></Table>
            {d.note && <p className="mt-2 text-[11px] text-muted">{d.note}</p>}
          </>
        )}
      </Async>
    </Card>
  )
}
