import { useState } from 'react'
import { Check, Clock, Info, X } from 'lucide-react'
import { api } from '../api'
import { Async, Callout, SkeletonBlock, useAction } from '../components/bits'
import { Badge, Card, PageHeader, Table, Tabs as SegTabs, type Tone } from '../components/legacy'
import { Button } from '../components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '../components/ui/sheet'
import { EmptyState } from '../components/ui/empty-state'
import { Tooltip } from '../components/ui/tooltip'
import { useAuth, useI18n } from '../context'
import { dateTime, gbp } from '../format'
import { useApi } from '../hooks'
import type { IncidentDetail, Strategy } from './Incidents'

export interface Approval { approval_id: number; incident_id: number; strategy_id: number; requested_by: string; reviewer_role: string; status: string; deadline: string; escalated: boolean; rationale: string | null; created_at: string; decided_at: string | null; incident_title: string; incident_type: string; strategy_title: string; action_type: string; expected_gbp: number | null; decided_by: string | null; decision: string | null; comment: string | null; hours_left: number | null }
const TONE: Record<string, Tone> = { pending: 'amber', approved: 'green', rejected: 'red', expired: 'slate', cancelled: 'slate' }

export default function Approvals() {
  const { t, td } = useI18n()
  const [status, setStatus] = useState<'pending' | 'approved' | 'rejected' | 'all'>('pending')
  const [open, setOpen] = useState<Approval | null>(null)
  const st = useApi(() => api.get<{ total: number; items: Approval[] }>('/approvals', { status: status === 'all' ? undefined : status, limit: 100 }), [status])
  return (
    <>
      <PageHeader title={t('nav.approvals')} subtitle={t('appr.subtitle')}
        actions={<SegTabs value={status} onChange={setStatus} items={(['pending', 'approved', 'rejected', 'all'] as const).map((s) => ({ id: s, label: s === 'all' ? t('common.all') : td('astatus', s) }))} />} />
      <Card bodyClass="!p-4">
        <Async state={st} skeleton={<SkeletonBlock rows={5} />}>
          {(d) => d.items.length === 0 ? <EmptyState title={t('appr.empty')} hint={t('appr.emptyHint')} /> : (
            <Table>
              <thead className="bg-card"><tr>{['appr.incident', 'appr.strategy', 'appr.requestedBy', 'appr.deadline', 'appr.expected', 'common.status'].map((k) => <th key={k} className="th">{t(k as 'common.status')}</th>)}</tr></thead>
              <tbody className="divide-y divide-line/60">
                {d.items.map((a) => (
                  <tr key={a.approval_id} className="cursor-pointer hover:bg-surface/40" onClick={() => setOpen(a)}>
                    <td className="td max-w-[18rem]"><div className="truncate font-medium" dir="auto">{a.incident_title}</div><div className="num text-[11px] text-muted">#{a.incident_id}, {td('itype', a.incident_type)}</div></td>
                    <td className="td max-w-[16rem] truncate" dir="auto">{a.strategy_title}</td>
                    <td className="td"><div>{a.requested_by}</div><div className="text-[11px] text-muted">{t('appr.reviewer')}: {td('role', a.reviewer_role)}</div></td>
                    <td className="td whitespace-nowrap">{a.status === 'pending' && a.hours_left !== null ? <span className={`inline-flex items-center gap-1 ${a.hours_left < 12 ? 'text-amber-400' : 'text-slate-300'}`}><Clock className="h-3.5 w-3.5" /><span className="num">{t('appr.hoursLeft', { h: Math.max(0, Math.round(a.hours_left)) })}</span></span> : <span className="num text-slate-400">{dateTime(a.deadline)}</span>}{a.escalated && <Badge tone="red" className="ms-2">{t('appr.escalated')}</Badge>}</td>
                    <td className="td num">{a.expected_gbp !== null ? gbp(a.expected_gbp) : <span className="text-muted">{t('inc.notQuantified')}</span>}</td>
                    <td className="td"><Badge tone={TONE[a.status] ?? 'slate'}>{td('astatus', a.status)}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Async>
      </Card>
      <ApprovalSheet a={open} onClose={() => setOpen(null)} onDone={() => { setOpen(null); st.reload() }} />
    </>
  )
}

const INPUT_KEYS = ['cost', 'risk', 'time', 'feasibility'] as const

function ApprovalSheet({ a, onClose, onDone }: { a: Approval | null; onClose: () => void; onDone: () => void }) {
  const { t, td } = useI18n()
  const { can, user } = useAuth()
  const { busy, run } = useAction()
  const [comment, setComment] = useState('')
  const inc = useApi(() => (a ? api.get<IncidentDetail>(`/incidents/${a.incident_id}`) : Promise.resolve(null)), [a?.incident_id])
  const own = !!a && a.requested_by === user?.username
  const pending = a?.status === 'pending'
  const decide = async (decision: 'approve' | 'reject') => {
    const r = await run(decision, () => api.post<{ applied: boolean }>(`/approvals/${a!.approval_id}/decide`, { decision, comment: comment || undefined }), (x) => (x.applied ? t(decision === 'approve' ? 'appr.approved' : 'appr.rejected') : t('appr.dup')))
    if (r) { setComment(''); onDone() }
  }
  const chosen: Strategy | undefined = inc.data?.strategies.find((s) => s.strategy_id === a?.strategy_id)
  const alts = (inc.data?.strategies ?? []).filter((s) => s.strategy_id !== a?.strategy_id)
  return (
    <Sheet open={!!a} onOpenChange={(o) => !o && onClose()}>
      <SheetContent closeLabel={t('common.close')} className="max-w-xl">
        {a && (
          <>
            <div className="border-b border-line p-5 pe-12"><SheetTitle><span dir="auto">{a.strategy_title}</span></SheetTitle>
              <SheetDescription className="mt-1 text-xs text-muted" dir="auto">{a.incident_title}</SheetDescription>
              <div className="mt-2 flex flex-wrap gap-2"><Badge tone={TONE[a.status] ?? 'slate'}>{td('astatus', a.status)}</Badge><Badge tone="blue">{a.action_type}</Badge>{a.escalated && <Badge tone="red">{t('appr.escalated')}</Badge>}</div></div>
            <div className="flex-1 space-y-5 overflow-y-auto p-5">
              {a.rationale && <p className="text-sm text-slate-300">{a.rationale}</p>}
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div className="rounded-lg border border-line p-3"><div className="label">{t('appr.expected')}</div><div className="num text-base font-semibold text-fg">{a.expected_gbp !== null ? gbp(a.expected_gbp) : t('inc.notQuantified')}</div></div>
                <div className="rounded-lg border border-line p-3"><div className="label">{t('appr.deadline')}</div><div className="num text-sm text-fg">{dateTime(a.deadline)}</div></div>
              </div>
              <Async state={inc} skeleton={<SkeletonBlock rows={3} h="h-12" />}>
                {() => (
                  <>
                    {chosen && (
                      <section><h4 className="label">{t('appr.costRisk')}</h4>
                        <div className="grid grid-cols-2 gap-2 text-xs">
                          {INPUT_KEYS.map((k) => { const v = (chosen.score_inputs[k] as { value: number; source: string } | undefined); return v ? <div key={k} className="rounded-lg border border-line p-2.5"><div className="text-muted">{td('wt', k)}</div><div className="num text-sm font-semibold text-fg">{(v.value * 100).toFixed(0)}%</div><div className="text-[11px] text-muted">{v.source}</div></div> : null })}
                        </div>
                        <p className="mt-2 text-xs text-muted">{t('appr.scoreNote', { score: chosen.score.toFixed(1) })}</p></section>
                    )}
                    <section><h4 className="label">{t('appr.alternatives')}</h4>
                      {alts.length === 0 ? <p className="text-xs text-muted">{t('appr.noAlts')}</p> : <ul className="space-y-1.5">{alts.map((s) => <li key={s.strategy_id} className="flex items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-xs"><span className="truncate" dir="auto">#{s.rank} {s.title}</span><span className="num text-slate-400">{s.score.toFixed(1)}</span></li>)}</ul>}
                    </section>
                  </>
                )}
              </Async>
              {a.decision && <Callout icon={<Info className="mt-0.5 h-3.5 w-3.5" />}>{t('appr.decidedBy', { who: a.decided_by ?? '', d: a.decision })}{a.comment ? ` — ${a.comment}` : ''}</Callout>}
            </div>
            {pending && (
              <div className="space-y-2 border-t border-line p-4">
                {!can('manager') ? <Callout tone="amber">{t('appr.needManager')}</Callout> : own ? <Callout tone="amber">{t('appr.own')}</Callout> : null}
                <textarea className="input min-h-[64px]" placeholder={t('appr.comment')} value={comment} maxLength={1000} onChange={(e) => setComment(e.target.value)} />
                <div className="flex gap-2">
                  <Tooltip content={own ? t('appr.own') : !can('manager') ? t('appr.needManager') : t('appr.approve')}><span className="flex-1"><Button variant="primary" className="w-full" disabled={!can('manager') || own} loading={busy === 'approve'} onClick={() => decide('approve')}><Check className="h-4 w-4" />{t('appr.approve')}</Button></span></Tooltip>
                  <Tooltip content={own ? t('appr.own') : t('appr.reject')}><span className="flex-1"><Button variant="danger" className="w-full" disabled={!can('manager') || own} loading={busy === 'reject'} onClick={() => decide('reject')}><X className="h-4 w-4" />{t('appr.reject')}</Button></span></Tooltip>
                </div>
              </div>
            )}
          </>
        )}
      </SheetContent>
    </Sheet>
  )
}
