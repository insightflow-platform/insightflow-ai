import { useEffect, useRef, useState } from 'react'
import { ArrowLeftRight, Cpu, RefreshCw, Rocket, Undo2 } from 'lucide-react'
import { api } from '../api'
import { Async, Callout, SkeletonBlock, Stat, useAction } from '../components/bits'
import { C } from '../components/charts'
import { Badge, Card, PageHeader, Table, type Tone } from '../components/legacy'
import { Button } from '../components/ui/button'
import { useAuth, useI18n } from '../context'
import { dateTime } from '../format'
import { useApi } from '../hooks'
import { cn } from '../lib/cn'

interface Mdl { model: string; description: string; retrainable: boolean; validation_metric: string; active: { version: number; artifact_version: string; trained_at: string; validation_value: number | null; promoted_at: string | null; data_window: Record<string, string>; features: string[]; artifact_sha256: string } | null; versions: number }
interface Health { model: string; status: string; prediction_available: boolean; issues: string[]; drift: { significant_features: number; moderate_features: number; computed_at: string } | null }
interface Version { id: number; version: number; status: string; validation_metric: string; validation_value: number | null; higher_is_better: boolean; trained_at: string; created_by: string; artifact_sha256: string; promoted_at: string | null; metrics: Record<string, unknown> }
interface Evaluation { id: number; version: number; kind: string; passed: boolean | null; created_at?: string }
interface Drift { computed: boolean; computed_at?: string; overall_status?: string; max_psi?: number; thresholds?: { moderate: number; significant: number }; features?: { feature: string; psi: number; status: string; latest_window: { n: number; origins: string } }[] }
interface Job { id: number; status: string; model_name: string; error: string | null; requested_by: string; created_at: string; finished_at: string | null; result?: Record<string, unknown> | null }
const VT: Record<string, Tone> = { active: 'green', candidate: 'amber', retired: 'slate' }
const DT: Record<string, Tone> = { stable: 'green', moderate: 'amber', significant: 'red' }

export default function Models() {
  const { t } = useI18n()
  const [sel, setSel] = useState<string | null>(null)
  const list = useApi(() => api.get<{ models: Mdl[] }>('/models'), [])
  const health = useApi(() => api.get<{ status: string; models: Health[] }>('/models/health'), [])
  const hmap = Object.fromEntries((health.data?.models ?? []).map((h) => [h.model, h]))
  useEffect(() => { if (!sel && list.data?.models.length) setSel(list.data.models[0].model) }, [list.data, sel])
  return (
    <>
      <PageHeader title={t('nav.models')} subtitle={t('mo.subtitle')} actions={health.data && <Badge tone={health.data.status === 'ok' ? 'green' : 'amber'}>{t('mo.registry')}: {health.data.status}</Badge>} />
      <Card bodyClass="!p-4">
        <Async state={list} skeleton={<SkeletonBlock rows={5} />}>
          {(d) => (
            <Table><thead className="bg-card"><tr><th className="th">{t('mo.model')}</th><th className="th">{t('mo.active')}</th><th className="th">{t('mo.validation')}</th><th className="th">{t('mo.trained')}</th><th className="th">{t('mo.drift')}</th><th className="th">{t('mo.health')}</th></tr></thead>
              <tbody className="divide-y divide-line/60">{d.models.map((m) => { const h = hmap[m.model]; return (
                <tr key={m.model} onClick={() => setSel(m.model)} className={cn('cursor-pointer hover:bg-surface/40', sel === m.model && 'bg-surface/60')}>
                  <td className="td max-w-[22rem]"><div className="font-mono text-xs font-medium text-fg">{m.model}</div><div className="truncate text-[11px] text-muted">{m.description}</div></td>
                  <td className="td">{m.active ? <Badge tone="green">v{m.active.version}</Badge> : <Badge tone="slate">-</Badge>} <span className="text-[11px] text-muted">/ {m.versions}</span></td>
                  <td className="td num">{m.active?.validation_value ?? '-'}<div className="text-[11px] text-muted">{m.validation_metric}</div></td>
                  <td className="td num text-slate-400">{m.active ? dateTime(m.active.trained_at) : '-'}</td>
                  <td className="td">{h?.drift ? <span className="flex gap-1"><Badge tone={h.drift.significant_features ? 'red' : 'green'}>{h.drift.significant_features} {t('mo.sig')}</Badge>{h.drift.moderate_features > 0 && <Badge tone="amber">{h.drift.moderate_features} {t('mo.mod')}</Badge>}</span> : <span className="text-xs text-muted">-</span>}</td>
                  <td className="td">{h ? <Badge tone={h.status === 'ok' ? 'green' : 'red'}>{h.status}{h.prediction_available ? '' : `, ${t('mo.unavail')}`}</Badge> : '-'}</td></tr>) })}</tbody></Table>
          )}
        </Async>
      </Card>
      {sel && <ModelDetail key={sel} name={sel} onChanged={() => { list.reload(); health.reload() }} retrainable={list.data?.models.find((m) => m.model === sel)?.retrainable ?? false} />}
    </>
  )
}

function ModelDetail({ name, retrainable, onChanged }: { name: string; retrainable: boolean; onChanged: () => void }) {
  const { t, td } = useI18n()
  const { can } = useAuth()
  const { busy, run } = useAction()
  const [job, setJob] = useState<Job | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const vs = useApi(() => api.get<{ versions: Version[]; evaluations: Evaluation[] }>(`/models/${name}/versions`), [name])
  const dr = useApi(() => api.get<Drift>(`/models/${name}/drift`), [name])

  const poll = (id?: number) => {
    window.clearTimeout(timer.current)
    api.get<{ job: Job | null }>(`/models/${name}/retrain/status`, { job_id: id }).then((r) => {
      setJob(r.job)
      if (r.job && ['queued', 'running'].includes(r.job.status)) timer.current = window.setTimeout(() => poll(r.job!.id), 3000)
      else if (id) { vs.reload(); dr.reload(); onChanged() }
    }).catch(() => undefined)
  }
  useEffect(() => { poll(); return () => window.clearTimeout(timer.current) }, [name]) // eslint-disable-line react-hooks/exhaustive-deps
  const running = !!job && ['queued', 'running'].includes(job.status)

  const retrain = async () => { const r = await run('retrain', () => api.post<{ job: Job }>(`/models/${name}/retrain`), t('mo.retrainStarted')); if (r) { setJob(r.job); poll(r.job.id) } }
  const promote = async (v: number) => { if (await run(`p${v}`, () => api.post(`/models/${name}/promote`, { version: v }), t('mo.promoted'))) { vs.reload(); onChanged() } }
  const rollback = async () => { if (await run('rb', () => api.post(`/models/${name}/rollback`), t('mo.rolledBack'))) { vs.reload(); onChanged() } }
  const refreshDrift = async () => { if (await run('drift', () => api.get(`/models/${name}/drift`, { refresh: true }), t('mo.driftDone'))) dr.reload() }

  return (
    <div className="mt-4 grid gap-4 xl:grid-cols-2">
      <Card title={<span className="flex items-center gap-2"><Cpu className="h-4 w-4 text-purple" />{name}</span>} subtitle={t('mo.versions')}
        action={can('admin') && <div className="flex gap-2"><Button size="sm" variant="outline" loading={busy === 'rb'} onClick={rollback}><Undo2 className="h-3.5 w-3.5" />{t('mo.rollback')}</Button>{retrainable && <Button size="sm" variant="primary" disabled={running} loading={busy === 'retrain'} onClick={retrain}><RefreshCw className="h-3.5 w-3.5" />{t('mo.retrain')}</Button>}</div>}>
        {job && <div className="mb-3"><Callout tone={job.status === 'failed' ? 'amber' : 'blue'}><span className="flex flex-wrap items-center gap-2"><Badge tone={job.status === 'succeeded' || job.status === 'done' ? 'green' : job.status === 'failed' ? 'red' : 'amber'}>{running && <RefreshCw className="h-3 w-3 animate-spin" />}{job.status}</Badge><span className="num">job #{job.id}</span><span>{job.requested_by}</span><span className="num">{dateTime(job.finished_at ?? job.created_at)}</span>{job.error && <span className="text-rose-300">{job.error}</span>}</span></Callout></div>}
        <Async state={vs} skeleton={<SkeletonBlock rows={3} />}>
          {(d) => (
            <>
              <Table><thead className="bg-card"><tr><th className="th">v</th><th className="th">{t('common.status')}</th><th className="th text-end">{t('mo.validation')}</th><th className="th">{t('mo.trained')}</th><th className="th">SHA</th><th className="th" /></tr></thead>
                <tbody className="divide-y divide-line/60">{d.versions.map((v) => (
                  <tr key={v.id}><td className="td num font-semibold">v{v.version}</td><td className="td"><Badge tone={VT[v.status] ?? 'slate'}>{v.status}</Badge></td><td className="td num text-end">{v.validation_value ?? '-'}<div className="text-[11px] text-muted">{v.higher_is_better ? '↑' : '↓'} {v.validation_metric}</div></td><td className="td num text-slate-400">{dateTime(v.trained_at)}</td><td className="td font-mono text-[11px] text-muted">{v.artifact_sha256.slice(0, 8)}</td>
                    <td className="td text-end">{can('admin') && v.status !== 'active' && <Button size="sm" variant="outline" loading={busy === `p${v.version}`} onClick={() => promote(v.version)}><Rocket className="h-3.5 w-3.5" />{t('mo.promote')}</Button>}</td></tr>))}</tbody></Table>
              <p className="mt-2 text-[11px] text-muted">{t('mo.gate')}</p>
              <h4 className="label mt-4">{t('mo.evals')}</h4>
              <ul className="space-y-1 text-xs">{d.evaluations.map((e) => <li key={e.id} className="flex items-center gap-2"><Badge tone="slate">v{e.version}</Badge><span className="text-slate-300">{e.kind}</span>{e.passed !== null && <Badge tone={e.passed ? 'green' : 'red'}>{e.passed ? t('mo.passed') : t('mo.failed')}</Badge>}</li>)}</ul>
            </>
          )}
        </Async>
      </Card>
      <Card title={<span className="flex items-center gap-2"><ArrowLeftRight className="h-4 w-4 text-cyan" />{t('mo.driftTitle')}</span>} subtitle={t('mo.driftSub')}
        action={can('admin') && <Button size="sm" variant="outline" loading={busy === 'drift'} onClick={refreshDrift}><RefreshCw className="h-3.5 w-3.5" />{t('mo.recompute')}</Button>}>
        <Async state={dr} skeleton={<SkeletonBlock rows={5} h="h-8" />}>
          {(d) => !d.computed || !d.features ? <p className="text-sm text-slate-400">{t('mo.noDrift')}</p> : (
            <>
              <div className="mb-3 grid grid-cols-2 gap-3"><Stat label={t('mo.overall')} value={d.overall_status} tone={d.overall_status === 'significant' ? 'bad' : d.overall_status === 'moderate' ? 'warn' : 'ok'} /><Stat label="max PSI" value={d.max_psi?.toFixed(2)} sub={d.computed_at && dateTime(d.computed_at)} /></div>
              <ul className="space-y-2">{d.features.map((f) => {
                const max = Math.max(...d.features!.map((x) => x.psi), 0.5)
                return <li key={f.feature} className="grid grid-cols-[minmax(0,9rem)_1fr_auto] items-center gap-3 text-xs"><span className="truncate font-mono text-slate-300" title={f.feature}>{f.feature}</span>
                  <div className="relative h-2 rounded-full bg-surface/50"><div className="h-full rounded-full" style={{ width: `${Math.min(100, (f.psi / max) * 100)}%`, background: f.status === 'significant' ? C.rose : f.status === 'moderate' ? C.amber : C.green }} /></div>
                  <Badge tone={DT[f.status] ?? 'slate'} className="num !min-w-[4.5rem] justify-center">{f.psi.toFixed(2)}</Badge></li>
              })}</ul>
              <p className="mt-3 text-[11px] text-muted">{t('mo.psiNote', { m: d.thresholds?.moderate ?? 0.1, s: d.thresholds?.significant ?? 0.25 })} {td('drift', d.overall_status ?? '')}</p>
            </>
          )}
        </Async>
      </Card>
    </div>
  )
}
