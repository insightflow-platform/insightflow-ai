import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Play, Siren, Sparkles } from 'lucide-react'
import { api } from '../api'
import { Async, Callout, Json, SevBadge, SimBadge, SkeletonBlock, useAction } from '../components/bits'
import { Badge, PageHeader, Select, Tabs as SegTabs } from '../components/legacy'
import { Button } from '../components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../components/ui/dialog'
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '../components/ui/sheet'
import { useAuth, useI18n } from '../context'
import { dateTime, gbp } from '../format'
import { useApi } from '../hooks'
import { cn } from '../lib/cn'
import { lazy, Suspense } from 'react'

const Anomalies = lazy(() => import('./Anomalies'))

export interface Strategy { strategy_id: number; strategy_key: string; title: string; description: string; action_type: string; score: number; score_inputs: Record<string, unknown>; weights: Record<string, number>; expected_gbp: number | null; rank: number }
export interface IncEvent { event_id: number; event_type: string; from_status: string | null; to_status: string | null; actor: string; note: string | null; created_at: string }
export interface Incident { incident_id: number; incident_type: string; title: string; description?: string; severity: string; status: string; source: string; as_of: string | null; impact_gbp: number | null; impact_note: string | null; created_by: string; created_at: string; updated_at: string }
export interface IncidentDetail extends Incident { evidence: Record<string, unknown>; scope: Record<string, unknown>; allowed_transitions: string[]; events: IncEvent[]; strategies: Strategy[] }
interface ListRes { total: number; items: Incident[]; by_status: Record<string, number> }

export const COLUMNS = ['detected', 'investigating', 'awaiting_approval', 'approved', 'executing', 'monitoring', 'resolved', 'rejected', 'failed', 'escalated'] as const
const COL_TONE: Record<string, string> = { detected: 'bg-slate-400', investigating: 'bg-blue-400', awaiting_approval: 'bg-amber-400', approved: 'bg-cyan-400', executing: 'bg-purple-400', monitoring: 'bg-indigo-400', resolved: 'bg-emerald-400', rejected: 'bg-rose-400', failed: 'bg-rose-500', escalated: 'bg-orange-400' }

export default function Incidents() {
  const { t } = useI18n()
  const [tab, setTab] = useState<'board' | 'alerts'>('board')
  return (
    <>
      <PageHeader title={t('nav.incidents')} subtitle={t('inc.subtitle')} actions={<SegTabs value={tab} onChange={setTab} items={[{ id: 'board', label: t('inc.board') }, { id: 'alerts', label: t('inc.alerts') }]} />} />
      {tab === 'board' ? <Board /> : <Suspense fallback={<SkeletonBlock rows={5} h="h-16" />}><Anomalies /></Suspense>}
    </>
  )
}

function Board() {
  const { t, td } = useI18n()
  const { can } = useAuth()
  const { busy, run } = useAction()
  const [type, setType] = useState('all')
  const [sev, setSev] = useState('all')
  const [open, setOpen] = useState<number | null>(null)
  const [loop, setLoop] = useState(false)
  const [dragOver, setDragOver] = useState<string | null>(null)
  const st = useApi(() => api.get<ListRes>('/incidents', { limit: 200 }), [])

  const filtered = useMemo(() => (st.data?.items ?? []).filter((i) => (type === 'all' || i.incident_type === type) && (sev === 'all' || i.severity === sev)), [st.data, type, sev])
  const types = useMemo(() => Array.from(new Set((st.data?.items ?? []).map((i) => i.incident_type))), [st.data])
  const move = async (id: number, to: string) => {
    const r = await run(`mv${id}`, () => api.post(`/incidents/${id}/transition`, { to }), t('inc.moved'))
    if (r) st.reload()
  }

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select value={type} onChange={setType} className="w-48"><option value="all">{t('inc.allTypes')}</option>{types.map((x) => <option key={x} value={x}>{td('itype', x)}</option>)}</Select>
        <Select value={sev} onChange={setSev} className="w-40"><option value="all">{t('inc.allSev')}</option>{['critical', 'high', 'medium', 'low'].map((x) => <option key={x} value={x}>{td('sev', x)}</option>)}</Select>
        <div className="ms-auto flex gap-2">
          {can('manager') && <Button variant="primary" onClick={() => setLoop(true)}><Play className="h-4 w-4" />{t('inc.runLoop')}</Button>}
        </div>
      </div>
      <Async state={st} skeleton={<div className="grid grid-flow-col gap-3 overflow-hidden">{Array.from({ length: 4 }, (_, i) => <SkeletonBlock key={i} rows={3} h="h-24" />)}</div>}>
        {() => (
          <div className="-mx-1 overflow-x-auto pb-3">
            <div className="flex min-w-max gap-3 px-1">
              {COLUMNS.map((c) => {
                const items = filtered.filter((i) => i.status === c)
                return (
                  <div key={c}
                    onDragOver={(e) => { if (can('analyst')) { e.preventDefault(); setDragOver(c) } }} onDragLeave={() => setDragOver(null)}
                    onDrop={(e) => { e.preventDefault(); setDragOver(null); const id = Number(e.dataTransfer.getData('text/plain')); const from = filtered.find((i) => i.incident_id === id); if (id && from && from.status !== c) void move(id, c) }}
                    className={cn('flex max-h-[calc(100vh-15rem)] min-h-[16rem] w-[280px] shrink-0 flex-col rounded-2xl border bg-surface/40 p-2.5 transition-colors', dragOver === c ? 'border-primary' : 'border-line/70')}>
                    <div className="mb-2 flex items-center gap-2 px-1 text-xs font-semibold text-muted">
                      <span className={cn('h-2 w-2 rounded-full', COL_TONE[c])} />{td('istatus', c)}<span className="num ms-auto rounded-full bg-card px-2 py-0.5 text-fg">{items.length}</span>
                    </div>
                    <div className="-me-1 flex-1 space-y-2 overflow-y-auto pe-1">
                      {items.length === 0 && <div className="rounded-lg border border-dashed border-line/70 px-3 py-6 text-center text-xs text-muted">{t('inc.emptyCol')}</div>}
                      {items.map((i) => (
                        <button key={i.incident_id} draggable={can('analyst')} onDragStart={(e) => e.dataTransfer.setData('text/plain', String(i.incident_id))} onClick={() => setOpen(i.incident_id)}
                          className={cn('block w-full rounded-xl border border-line/70 bg-card p-3 text-start shadow-sm transition-colors hover:border-primary/50', busy === `mv${i.incident_id}` && 'opacity-50')}>
                          <div className="flex items-center justify-between gap-2"><SevBadge sev={i.severity} /><span className="num text-xs text-muted">#{i.incident_id}</span></div>
                          <div className="mt-2 line-clamp-2 text-sm font-medium leading-snug text-fg" dir="auto">{i.title}</div>
                          <div className="mt-2 flex items-center justify-between gap-2 text-xs text-muted"><span>{td('itype', i.incident_type)}</span><span className="num">{i.impact_gbp !== null ? gbp(i.impact_gbp) : t('inc.noImpact')}</span></div>
                        </button>
                      ))}
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        )}
      </Async>
      <IncidentSheet id={open} onClose={() => setOpen(null)} onChanged={st.reload} />
      <LoopDialog open={loop} onClose={() => setLoop(false)} onDone={st.reload} />
    </>
  )
}

export function IncidentSheet({ id, onClose, onChanged }: { id: number | null; onClose: () => void; onChanged: () => void }) {
  const { t, td } = useI18n()
  const { can, user } = useAuth()
  const { busy, run } = useAction()
  const st = useApi(() => (id ? api.get<IncidentDetail>(`/incidents/${id}`) : Promise.resolve(null)), [id])
  const d = st.data
  const refresh = () => { st.reload(); onChanged() }
  const requestApproval = async (s: Strategy) => {
    const r = await run(`ap${s.strategy_id}`, () => api.post<{ duplicate: boolean }>('/approvals', { incident_id: d!.incident_id, strategy_id: s.strategy_id, idempotency_key: `ui:${d!.incident_id}:${s.strategy_id}:${user?.username}`, rationale: `Requested from the incident view (score ${s.score})` }), (x) => (x.duplicate ? t('inc.dupApproval') : t('inc.approvalRequested')))
    if (r) refresh()
  }
  return (
    <Sheet open={id !== null} onOpenChange={(o) => !o && onClose()}>
      <SheetContent closeLabel={t('common.close')} className="max-w-2xl">
        <div className="border-b border-line p-5 pe-12">
          <SheetTitle>{d ? <span dir="auto">{d.title}</span> : t('inc.loading')}</SheetTitle>
          <SheetDescription className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
            {d && <><SevBadge sev={d.severity} /><Badge tone="blue">{td('istatus', d.status)}</Badge><span>{td('itype', d.incident_type)}</span><span className="num">#{d.incident_id}</span>{d.as_of && <SimBadge />}</>}
          </SheetDescription>
        </div>
        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          <Async state={st} skeleton={<SkeletonBlock rows={5} h="h-14" />}>
            {(x) => !x ? null : (
              <>
                {x.description && <p className="text-sm text-slate-300">{x.description}</p>}
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div className="rounded-lg border border-line p-3"><div className="label">{t('inc.impact')}</div><div className="num text-base font-semibold text-fg">{x.impact_gbp !== null ? gbp(x.impact_gbp) : t('inc.notQuantified')}</div>{x.impact_note && <div className="mt-1 text-muted">{x.impact_note}</div>}</div>
                  <div className="rounded-lg border border-line p-3"><div className="label">{t('inc.source')}</div><div className="text-slate-200">{x.source}</div><div className="num mt-1 text-muted">{dateTime(x.created_at)}, {x.created_by}</div>{x.as_of && <div className="num text-muted">as_of {x.as_of}</div>}</div>
                </div>

                <section>
                  <h4 className="label">{t('inc.transitions')}</h4>
                  {x.allowed_transitions.length === 0 ? <p className="text-xs text-muted">{t('inc.noTransitions')}</p> : (
                    <div className="flex flex-wrap gap-2">
                      {x.allowed_transitions.map((to) => (
                        <Button key={to} size="sm" variant="outline" disabled={!can('analyst')} loading={busy === `t${to}`}
                          onClick={async () => { if (await run(`t${to}`, () => api.post(`/incidents/${x.incident_id}/transition`, { to }), t('inc.moved'))) refresh() }}>→ {td('istatus', to)}</Button>
                      ))}
                    </div>
                  )}
                  <p className="mt-1.5 text-[11px] text-muted">{t('inc.transHint')}</p>
                </section>

                <section>
                  <div className="mb-2 flex items-center justify-between"><h4 className="label !mb-0">{t('inc.evidence')}</h4></div>
                  <Evidence ev={x.evidence} />
                </section>

                <section>
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h4 className="label !mb-0">{t('inc.strategies')}</h4>
                    {can('analyst') && <Button size="sm" variant="outline" loading={busy === 'gen'} onClick={async () => { if (await run('gen', () => api.post(`/incidents/${x.incident_id}/strategies/generate`), t('inc.generated'))) refresh() }}><Sparkles className="h-3.5 w-3.5" />{t('inc.generate')}</Button>}
                  </div>
                  {x.strategies.length === 0 ? <p className="text-xs text-muted">{t('inc.noStrategies')}</p> : (
                    <div className="space-y-2">
                      {x.strategies.map((s) => (
                        <div key={s.strategy_id} className="rounded-lg border border-line p-3">
                          <div className="flex items-start justify-between gap-2"><div className="text-sm font-medium text-slate-100">#{s.rank} {s.title}</div><Badge tone="purple">{t('inc.score')} <span className="num">{s.score.toFixed(1)}</span></Badge></div>
                          <p className="mt-1 text-xs text-slate-400">{s.description}</p>
                          <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
                            {Object.entries(s.weights).map(([k, w]) => <span key={k} className="rounded border border-line px-1.5 py-0.5 text-slate-400">{td('wt', k)} <span className="num text-slate-200">{(w * 100).toFixed(0)}%</span></span>)}
                          </div>
                          <div className="mt-2 flex items-center justify-between gap-2 text-xs"><span className="text-muted">{s.action_type}, <span className="num">{s.expected_gbp !== null ? gbp(s.expected_gbp) : t('inc.notQuantified')}</span></span>
                            {can('analyst') && x.status === 'investigating' && <Button size="sm" variant="secondary" loading={busy === `ap${s.strategy_id}`} onClick={() => requestApproval(s)}>{t('inc.requestApproval')}</Button>}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                <section>
                  <h4 className="label">{t('inc.timeline')}</h4>
                  <ol className="relative space-y-3 border-s border-line ps-4">
                    {x.events.map((e) => (
                      <li key={e.event_id} className="relative text-xs">
                        <span className="absolute -start-[21px] top-1 h-2 w-2 rounded-full bg-primary" />
                        <div className="flex flex-wrap items-center gap-2 text-slate-200"><span className="font-medium">{e.to_status ? td('istatus', e.to_status) : e.event_type}</span>{e.from_status && <span className="text-muted">← {td('istatus', e.from_status)}</span>}<span className="num ms-auto text-muted">{dateTime(e.created_at)}</span></div>
                        <div className="text-muted">{e.actor}{e.note ? `, ${e.note}` : ''}</div>
                      </li>
                    ))}
                  </ol>
                </section>
              </>
            )}
          </Async>
        </div>
      </SheetContent>
    </Sheet>
  )
}

function Evidence({ ev }: { ev: Record<string, unknown> }) {
  const { t } = useI18n()
  const seg = ev.segments as Record<string, { customers: number; rev365_gbp: number; recommended_action: string; avg_churn_probability: number | null; run_rate_exposure_90d_gbp: number }> | undefined
  const sel = ev.selection as { rule?: string; method?: string } | undefined
  return (
    <div className="space-y-3">
      {seg && (
        <div className="overflow-hidden rounded-lg border border-line">
          <table className="w-full text-xs"><thead className="bg-card"><tr><th className="th">{t('inc.tier')}</th><th className="th text-end">{t('inc.customers')}</th><th className="th text-end">{t('inc.rev365')}</th><th className="th text-end">{t('inc.exposure')}</th></tr></thead>
            <tbody className="divide-y divide-line/60">{Object.entries(seg).map(([k, v]) => <tr key={k}><td className="td capitalize">{k}</td><td className="td num text-end">{v.customers}</td><td className="td num text-end">{gbp(v.rev365_gbp)}</td><td className="td num text-end">{gbp(v.run_rate_exposure_90d_gbp)}</td></tr>)}</tbody></table>
        </div>
      )}
      {sel?.rule && <p className="text-xs text-slate-400"><span className="text-muted">{t('inc.selection')}:</span> {sel.rule}</p>}
      <details className="text-xs"><summary className="cursor-pointer text-slate-400 hover:text-fg">{t('inc.rawEvidence')}</summary><div className="mt-2"><Json value={ev} /></div></details>
    </div>
  )
}

interface LoopRes { replayed: boolean; scenario: string; as_of: string; simulated: boolean; explanation: string; incident_id: number; status: string; steps: { step: string; status: string; from: string | null; to: string | null; actor: string; at: string; note: string | null }[]; summary: Record<string, number> }

export function LoopDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const { t, td } = useI18n()
  const { busy, run } = useAction()
  const [scenario, setScenario] = useState('churn_retention')
  const [res, setRes] = useState<LoopRes | null>(null)
  const go = async () => {
    const r = await run('loop', () => api.post<LoopRes>('/closed-loop/run', { scenario, run_key: `ui-${scenario}-${Date.now()}` }, undefined, { timeoutMs: 120000 }), t('inc.loopDone'))
    if (r) { setRes(r); onDone() }
  }
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) { onClose(); setRes(null) } }}>
      <DialogContent closeLabel={t('common.close')} className="max-w-xl">
        <DialogTitle>{t('inc.runLoop')}</DialogTitle>
        <DialogDescription>{t('inc.loopHint')}</DialogDescription>
        <div className="mt-4 space-y-3">
          <Select value={scenario} onChange={setScenario}><option value="churn_retention">{td('scn', 'churn_retention')}</option><option value="cancellation_leakage">{td('scn', 'cancellation_leakage')}</option></Select>
          <Callout tone="purple">{t('flag.simNote')}</Callout>
          <Button variant="primary" loading={busy === 'loop'} onClick={go}><Play className="h-4 w-4" />{t('inc.runLoop')}</Button>
          {res && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2 text-xs"><SimBadge /><Badge tone="green">{td('istatus', res.status)}</Badge>{res.replayed && <Badge tone="slate">{t('inc.replayed')}</Badge>}<Link className="text-primary hover:underline" to="/app/impact">{t('nav.impact')}</Link></div>
              <p className="text-xs text-slate-400">{res.explanation}</p>
              <ol className="max-h-56 space-y-1 overflow-auto rounded-lg border border-line p-2 text-xs">
                {res.steps.map((s, i) => <li key={i} className="flex gap-2"><Badge tone={s.status === 'ok' ? 'green' : 'red'}>{s.step}</Badge><span className="text-slate-400">{s.to ? `${s.from ?? ''} → ${s.to}` : ''} {s.note ?? ''}</span></li>)}
              </ol>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
export { Siren }
