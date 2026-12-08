import { X } from 'lucide-react'
import { useI18n } from '../../context'
import type { Key } from '../../i18n'
import { cn } from '../../lib/cn'
import { iconFor, KIND_TONE } from './icons'
import { bi, nodeTypeLabel, paramsOf, type Model } from './model'

const LONG = new Set(['code', 'prompt', 'schema', 'body', 'output', 'tool'])
const ORDER = ['method', 'path', 'cron', 'event', 'model', 'temperature', 'calls', 'wait_sub', 'condition', 'routes', 'resume', 'limit', 'wait',
  'batch', 'field', 'mode', 'table', 'window', 'respond', 'code_http', 'subject', 'retries', 'input', 'tool', 'body', 'prompt', 'schema', 'code', 'output', 'text']

export function NodePanel({ m, id, onClose, onSelect, className }: { m: Model; id: string; onClose: () => void; onSelect: (id: string) => void; className?: string }) {
  const { t, lang } = useI18n()
  const n = m.byId.get(id)
  if (!n) return null
  const Icon = iconFor(n.type)
  const tone = KIND_TONE[m.errNodes.has(id) ? 'error' : n.kind]
  const si = m.stageOf.get(id)
  const stage = si !== undefined ? m.doc.steps[si] : undefined
  const p = paramsOf(m.id, id)?.p ?? {}
  const keys = Object.keys(p).sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b))
  const short = keys.filter((k) => !LONG.has(k))
  const long = keys.filter((k) => LONG.has(k))
  const outs = m.edges.filter((e) => e.from === id && e.role !== 'ai')
  const subs = m.edges.filter((e) => e.to === id && e.role === 'ai').map((e) => e.from)
  const parent = m.parentOf.get(id)
  const ins = m.edges.filter((e) => e.to === id && e.role !== 'ai').map((e) => e.from)
  const outLabel = (l: string, role: string) => role === 'error' ? t('wf.edge.error') : role === 'fallback' ? t('wf.edge.fallback')
    : l === 'true' ? t('wf.edge.yes') : l === 'false' ? t('wf.edge.no') : l === 'main' ? t('wf.node.next') : l
  const val = (k: string) => {
    const v = p[k]
    if (k === 'wait_sub') return v ? t('wf.node.waits') : t('wf.node.noWait')
    return String(v)
  }
  const NodeLink = ({ to }: { to: string }) => (
    <button type="button" onClick={() => onSelect(to)} className="rounded-full border border-line bg-card/60 px-2.5 py-0.5 text-[12.5px] text-fg transition-colors hover:border-primary/60 hover:text-primary">{to}</button>
  )

  return (
    <aside className={cn('glass-strong flex max-h-full flex-col overflow-hidden !bg-card/[0.97]', className)} aria-label={t('wf.node.panel')}>
      <header className="flex items-start gap-3 border-b border-line/70 p-4">
        <span className={cn('grid h-10 w-10 shrink-0 place-items-center rounded-xl', tone.tile, tone.text)}><Icon className="h-5 w-5" strokeWidth={1.9} /></span>
        <div className="min-w-0 flex-1">
          <h3 className="break-words text-[17px] font-semibold leading-tight tracking-[-0.02em] text-fg" dir="ltr">{n.id}</h3>
          <p className="mt-0.5 text-[13px] text-muted"><span dir="ltr">{nodeTypeLabel(n.type)}</span>{' '}<span className="font-mono text-[11.5px]" dir="ltr">({n.type})</span></p>
        </div>
        <button type="button" onClick={onClose} aria-label={t('common.close')} className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-muted transition-colors hover:bg-surface hover:text-fg"><X className="h-4 w-4" /></button>
      </header>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4 text-[14px]">
        {stage && (
          <section>
            <h4 className="text-[12.5px] font-medium text-muted">{t('wf.node.stage', { n: (si ?? 0) + 1 })}</h4>
            <p className="mt-1 font-semibold text-fg">{bi(stage.title, lang)}</p>
            <p className="mt-1 leading-relaxed text-slate-300">{bi(stage.detail, lang)}</p>
          </section>
        )}
        {short.length > 0 && (
          <section>
            <h4 className="text-[12.5px] font-medium text-muted">{t('wf.node.settings')}</h4>
            <dl className="mt-2 divide-y divide-line/60 rounded-xl border border-line/70">
              {short.map((k) => (
                <div key={k} className="grid grid-cols-[minmax(0,7.5rem)_minmax(0,1fr)] gap-3 px-3 py-2">
                  <dt className="text-[12.5px] text-muted">{t(`wf.p.${k}` as Key)}</dt>
                  <dd className="break-words font-mono text-[12.5px] text-fg" dir="ltr">{val(k)}</dd>
                </div>
              ))}
            </dl>
          </section>
        )}
        {long.map((k) => (
          <section key={k}>
            <h4 className="text-[12.5px] font-medium text-muted">{t(`wf.p.${k}` as Key)}</h4>
            <pre dir="ltr" className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-xl border border-line/70 bg-surface/50 p-3 font-mono text-[11.5px] leading-relaxed text-slate-200">{String(p[k])}</pre>
          </section>
        ))}
        {(ins.length > 0 || outs.length > 0 || subs.length > 0 || parent) && (
          <section className="space-y-2.5">
            <h4 className="text-[12.5px] font-medium text-muted">{t('wf.node.links')}</h4>
            {parent && <div className="flex flex-wrap items-center gap-1.5"><span className="text-[12.5px] text-muted">{t('wf.node.plugsInto')}</span><NodeLink to={parent} /></div>}
            {ins.length > 0 && <div className="flex flex-wrap items-center gap-1.5"><span className="text-[12.5px] text-muted">{t('wf.node.from')}</span>{[...new Set(ins)].map((x) => <NodeLink key={x} to={x} />)}</div>}
            {outs.map((e) => (
              <div key={e.key} className="flex flex-wrap items-center gap-1.5">
                <span className={cn('text-[12.5px]', e.role === 'error' ? 'text-crit' : e.role === 'fallback' ? 'text-warn' : 'text-muted')}>{outLabel(e.label, e.role)}</span>
                <NodeLink to={e.to} />
              </div>
            ))}
            {subs.length > 0 && <div className="flex flex-wrap items-center gap-1.5"><span className="text-[12.5px] text-muted">{t('wf.node.uses')}</span>{subs.map((x) => <NodeLink key={x} to={x} />)}</div>}
          </section>
        )}
        <p className="text-[12px] leading-relaxed text-muted">{t('wf.node.source', { file: m.g.file })}</p>
      </div>
    </aside>
  )
}
