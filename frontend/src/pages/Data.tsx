import { useRef, useState } from 'react'
import { Database, FileUp, RotateCcw } from 'lucide-react'
import { api } from '../api'
import { Async, Callout, SkeletonBlock, Stat, useAction } from '../components/bits'
import { Badge, Card, PageHeader, Select, Table, type Tone } from '../components/legacy'
import { Button } from '../components/ui/button'
import { EmptyState } from '../components/ui/empty-state'
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '../components/ui/sheet'
import { useAuth, useI18n } from '../context'
import { dateShort, dateTime, num, plainPct } from '../format'
import { useApi } from '../hooks'

interface Recon { total: number; imported: number; rejected: number; duplicate: number; pending: number; balanced: boolean }
interface Batch { id: number; source_name: string; filename: string; status: string; quality_score: number | null; error: string | null; uploaded_by: string; created_at: string; core_loaded: boolean; reconciliation: Recon; file_bytes: number; checkpoint: Record<string, unknown> }
interface BatchDetail extends Batch { quarantine_sample: { row_no: number; raw: Record<string, unknown>; reasons: string[] }[]; events: { action: string; actor: string; detail: unknown; created_at: string }[] }
interface Sources { sources: { name: string; type: string; status: string; rows?: number; date_range?: string[]; customers?: number; products?: number; note?: string; batches?: number; last_upload?: string; awaiting_approval?: number; approved?: number; rejected_or_failed?: number; avg_quality_score?: number | null }[]; upload_limits: { max_bytes: number; max_rows: number }; accepted_formats: string[]; google_sheets_url_fetch: string }
interface Quality { core_dataset: { lines: number; guest_checkout_pct: number; non_positive_price_lines: number; cancellation_lines: number; non_product_lines: number; note: string }; ingestion: { batches: number; avg_quality_score: number | null; rows: { total: number; imported: number; pending: number; rejected: number; duplicate: number } }; rules: { required_columns: string[]; quarantine_reasons: string[]; quality_score: string; duplicate_key: string } }
const BT: Record<string, Tone> = { awaiting_approval: 'amber', approved: 'green', rejected: 'red', failed: 'red', processing: 'blue', received: 'slate' }

export default function Data() {
  const { t, td } = useI18n()
  const { can } = useAuth()
  const [status, setStatus] = useState('all')
  const [open, setOpen] = useState<number | null>(null)
  const src = useApi(() => api.get<Sources>('/data/sources'), [])
  const qual = useApi(() => api.get<Quality>('/data/quality'), [])
  const bat = useApi(() => api.get<{ items: Batch[] }>('/data/batches', { status: status === 'all' ? undefined : status, limit: 50 }), [status])
  return (
    <>
      <PageHeader title={t('nav.data')} subtitle={t('ds.subtitle')} />
      <Async state={src} skeleton={<SkeletonBlock rows={2} h="h-28" />}>
        {(d) => (
          <div className="grid gap-4 2xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
            {d.sources.filter((s) => s.type === 'database').map((s) => (
              <Card key={s.name} title={<span className="flex items-center gap-2"><Database className="h-4 w-4 text-primary" /><span dir="auto">{s.name}</span></span>} action={<Badge tone="green">{td('dsrc', s.status)}</Badge>}>
                <div className="grid grid-cols-3 gap-3"><Stat label={t('ds.rows')} value={num(s.rows)} /><Stat label={t('ds.customers')} value={num(s.customers)} /><Stat label={t('ds.products')} value={num(s.products)} /></div>
                <p className="mt-3 text-xs text-muted"><span className="num">{dateShort(s.date_range?.[0])} - {dateShort(s.date_range?.[1])}</span>, {s.note}</p>
              </Card>
            ))}
            {d.sources.some((s) => s.type !== 'database') && (
              <Card title={<span className="flex items-center gap-2"><FileUp className="h-4 w-4 text-primary" />{t('ds.batches')}</span>} subtitle={<>{t('ds.formats', { f: d.accepted_formats.join(', '), mb: Math.round(d.upload_limits.max_bytes / 1048576), rows: num(d.upload_limits.max_rows) })}</>}>
                <Table maxHeight="max-h-[19rem]">
                  <thead className="sticky top-0 z-10 bg-card"><tr><th className="th">{t('ds.file')}</th><th className="th text-end">{t('ds.batches')}</th><th className="th text-end">{t('ds.awaiting')}</th><th className="th text-end">{t('ds.approved')}</th><th className="th text-end">{t('ds.rejected')}</th><th className="th">{t('ds.lastUpload')}</th></tr></thead>
                  <tbody className="divide-y divide-line/60">
                    {d.sources.filter((s) => s.type !== 'database').map((s) => (
                      <tr key={s.name}>
                        <td className="td max-w-[12rem] truncate font-medium" dir="auto" title={s.name}>{s.name}</td>
                        <td className="td num text-end">{s.batches}</td>
                        <td className={`td num text-end ${s.awaiting_approval ? 'font-semibold text-amber-300' : ''}`}>{s.awaiting_approval}</td>
                        <td className="td num text-end">{s.approved}</td>
                        <td className="td num text-end">{s.rejected_or_failed}</td>
                        <td className="td num text-muted">{s.last_upload ? dateShort(s.last_upload) : '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </Card>
            )}
          </div>
        )}
      </Async>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card title={t('ds.batchesTitle')} action={<div className="flex items-center gap-2"><Select value={status} onChange={setStatus} className="w-44"><option value="all">{t('common.all')}</option>{['awaiting_approval', 'approved', 'rejected', 'failed'].map((s) => <option key={s} value={s}>{td('bstatus', s)}</option>)}</Select>{can('analyst') && <Upload onDone={() => { bat.reload(); src.reload(); qual.reload() }} />}</div>}>
          <Async state={bat} skeleton={<SkeletonBlock rows={4} />}>
            {(d) => d.items.length === 0 ? <EmptyState title={t('ds.noBatches')} hint={t('ds.noBatchesHint')} /> : (
              <Table maxHeight="max-h-[26rem]"><thead className="sticky top-0 bg-card"><tr><th className="th">{t('ds.file')}</th><th className="th">{t('common.status')}</th><th className="th text-end">{t('ds.quality')}</th><th className="th text-end">{t('ds.imported')}</th><th className="th text-end">{t('ds.rejectedRows')}</th><th className="th text-end">{t('ds.dups')}</th><th className="th text-end">{t('ds.pending')}</th><th className="th">{t('common.date')}</th></tr></thead>
                <tbody className="divide-y divide-line/60">{d.items.map((b) => (
                  <tr key={b.id} onClick={() => setOpen(b.id)} className="cursor-pointer hover:bg-surface/40"><td className="td max-w-[14rem]"><div className="truncate font-medium">{b.filename}</div><div className="text-[11px] text-muted">#{b.id}, {b.uploaded_by}</div></td>
                    <td className="td"><Badge tone={BT[b.status] ?? 'slate'}>{td('bstatus', b.status)}</Badge></td><td className="td num text-end">{b.quality_score === null ? '-' : plainPct(b.quality_score, 1)}</td>
                    <td className="td num text-end">{b.reconciliation.imported}</td><td className="td num text-end">{b.reconciliation.rejected}</td><td className="td num text-end">{b.reconciliation.duplicate}</td><td className="td num text-end">{b.reconciliation.pending}</td><td className="td num whitespace-nowrap text-slate-400">{dateTime(b.created_at)}</td></tr>))}</tbody></Table>
            )}
          </Async>
        </Card>
        <Card title={t('ds.qualityTitle')}>
          <Async state={qual} skeleton={<SkeletonBlock rows={4} h="h-8" />}>
            {(q) => (
              <div className="space-y-3 text-xs">
                <div className="grid grid-cols-2 gap-2"><Stat label={t('ds.guest')} value={plainPct(q.core_dataset.guest_checkout_pct)} /><Stat label={t('ds.cancelLines')} value={num(q.core_dataset.cancellation_lines)} /><Stat label={t('ds.badPrice')} value={num(q.core_dataset.non_positive_price_lines)} /><Stat label={t('ds.avgScore')} value={q.ingestion.avg_quality_score === null ? '-' : plainPct(q.ingestion.avg_quality_score, 1)} /></div>
                <p className="text-muted">{q.core_dataset.note}</p>
                <div><div className="label">{t('ds.required')}</div><div className="flex flex-wrap gap-1">{q.rules.required_columns.map((c) => <code key={c} className="rounded bg-surface px-1.5 py-0.5 font-mono text-[11px] text-slate-300">{c}</code>)}</div></div>
                <div><div className="label">{t('ds.scoreRule')}</div><code className="text-[11px] text-slate-400">{q.rules.quality_score}</code></div>
              </div>
            )}
          </Async>
        </Card>
      </div>
      <BatchSheet id={open} onClose={() => setOpen(null)} onChanged={() => { bat.reload(); src.reload(); qual.reload() }} />
    </>
  )
}

function Upload({ onDone }: { onDone: () => void }) {
  const { t } = useI18n()
  const { busy, run } = useAction()
  const ref = useRef<HTMLInputElement>(null)
  const pick = async (f?: File) => {
    if (!f) return
    const fd = new FormData(); fd.append('file', f); fd.append('source_name', 'manual upload')
    const r = await run('up', () => api.postForm<{ batch_id?: number; id?: number }>('/data/upload', fd), t('ds.uploaded'))
    if (ref.current) ref.current.value = ''
    if (r) onDone()
  }
  return <><input ref={ref} type="file" accept=".csv,.xlsx" className="hidden" onChange={(e) => pick(e.target.files?.[0])} /><Button variant="primary" loading={busy === 'up'} onClick={() => ref.current?.click()}><FileUp className="h-4 w-4" />{t('ds.upload')}</Button></>
}

function BatchSheet({ id, onClose, onChanged }: { id: number | null; onClose: () => void; onChanged: () => void }) {
  const { t, td } = useI18n()
  const { can } = useAuth()
  const { busy, run } = useAction()
  const st = useApi(() => (id ? api.get<BatchDetail>(`/data/batches/${id}`) : Promise.resolve(null)), [id])
  const done = () => { st.reload(); onChanged() }
  return (
    <Sheet open={id !== null} onOpenChange={(o) => !o && onClose()}>
      <SheetContent closeLabel={t('common.close')} className="max-w-2xl">
        <div className="border-b border-line p-5 pe-12"><SheetTitle>{st.data?.filename ?? t('inc.loading')}</SheetTitle><SheetDescription className="mt-1 text-xs text-muted">{st.data && <span className="flex flex-wrap items-center gap-2"><Badge tone={BT[st.data.status] ?? 'slate'}>{td('bstatus', st.data.status)}</Badge><span className="num">#{st.data.id}, {st.data.uploaded_by}</span></span>}</SheetDescription></div>
        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          <Async state={st} skeleton={<SkeletonBlock rows={4} h="h-14" />}>
            {(b) => !b ? null : (
              <>
                {b.error && <Callout tone="amber">{b.error}</Callout>}
                <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
                  <Stat label={t('ds.total')} value={b.reconciliation.total} /><Stat label={t('ds.imported')} value={b.reconciliation.imported} tone="ok" /><Stat label={t('ds.rejectedRows')} value={b.reconciliation.rejected} tone={b.reconciliation.rejected ? 'bad' : undefined} /><Stat label={t('ds.dups')} value={b.reconciliation.duplicate} /><Stat label={t('ds.pending')} value={b.reconciliation.pending} tone={b.reconciliation.pending ? 'warn' : undefined} /><Stat label={t('ds.quality')} value={b.quality_score === null ? '-' : plainPct(b.quality_score, 1)} />
                </div>
                <p className="text-xs text-muted">{b.reconciliation.balanced ? t('ds.balanced') : t('ds.notBalanced')}, {t('ds.coreLoaded')}: {b.core_loaded ? t('common.yes') : t('common.no')}</p>
                {can('admin') && (
                  <div className="flex flex-wrap gap-2">
                    <Button variant="primary" size="sm" disabled={b.status !== 'awaiting_approval'} loading={busy === 'approve'} onClick={async () => { if (await run('approve', () => api.post(`/data/batches/${b.id}/approve`, {}), t('ds.approvedMsg'))) done() }}>{t('ds.approve')}</Button>
                    <Button variant="danger" size="sm" disabled={!['awaiting_approval', 'failed'].includes(b.status)} loading={busy === 'reject'} onClick={async () => { if (await run('reject', () => api.post(`/data/batches/${b.id}/reject`, {}), t('ds.rejectedMsg'))) done() }}>{t('ds.reject')}</Button>
                    <Button variant="outline" size="sm" loading={busy === 'reproc'} onClick={async () => { if (await run('reproc', () => api.post(`/data/batches/${b.id}/reprocess`, { resume: false }), t('ds.reprocessed'))) done() }}><RotateCcw className="h-3.5 w-3.5" />{t('ds.reprocess')}</Button>
                  </div>
                )}
                <section><h4 className="label">{t('ds.quarantine')}</h4>
                  {b.quarantine_sample.length === 0 ? <p className="text-xs text-muted">{t('ds.noQuarantine')}</p> : (
                    <Table maxHeight="max-h-72"><thead className="sticky top-0 bg-card"><tr><th className="th">{t('ds.row')}</th><th className="th">{t('ds.reasons')}</th><th className="th">{t('ds.raw')}</th></tr></thead>
                      <tbody className="divide-y divide-line/60">{b.quarantine_sample.map((q) => <tr key={q.row_no}><td className="td num">{q.row_no}</td><td className="td"><div className="flex flex-wrap gap-1">{q.reasons.map((r) => <Badge key={r} tone="red">{r}</Badge>)}</div></td><td className="td max-w-[16rem] truncate font-mono text-[11px] text-muted" dir="ltr">{JSON.stringify(q.raw)}</td></tr>)}</tbody></Table>
                  )}
                </section>
                <section><h4 className="label">{t('ds.events')}</h4><ol className="space-y-1 text-xs">{b.events.map((e, i) => <li key={i} className="flex gap-2"><span className="num text-muted">{dateTime(e.created_at)}</span><span className="font-medium text-slate-200">{e.action}</span><span className="text-muted">{e.actor}</span></li>)}</ol></section>
              </>
            )}
          </Async>
        </div>
      </SheetContent>
    </Sheet>
  )
}
