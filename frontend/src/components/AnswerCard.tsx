import { useState } from 'react'
import { Bot, CalendarRange, CheckCircle2, Clock, Database, Download, Info, ListTree, ShieldAlert, ShieldCheck, Table2, Terminal, ThumbsDown, ThumbsUp, TriangleAlert, Wrench, BarChart3 } from 'lucide-react'
import { useI18n } from '../context'
import { dateShort } from '../format'
import type { ChartSpec, ChatResponse, DataPeriod, HistoryItem } from '../types'
import { ChatChart } from './ChatChart'
import { Markdown } from './Markdown'
import { ResultTable } from './ResultTable'
import { Badge, Collapsible, CopyButton } from './legacy'

/** Normalised view model so live answers and restored history entries render identically. */
export interface Answer {
  requestId: string | null
  engine: string | null
  question: string
  answer: string
  status: string
  sql: string | null
  dataPeriod: DataPeriod | null
  coverage: DataPeriod | null
  columns: string[]
  rows: (string | number | null)[][]
  rowCount: number
  chart: ChartSpec | null
  chartUrl: string | null
  latencyMs: number | null
  tools: string[]
  attempts: ChatResponse['sql_attempts'] | null
}

export const fromChat = (r: ChatResponse): Answer => ({
  requestId: r.request_id, engine: r.engine, question: r.question, answer: r.answer, status: r.status, sql: r.sql ?? r.executed_sql, dataPeriod: r.data_period, coverage: r.dataset_coverage,
  columns: r.columns, rows: r.rows, rowCount: r.row_count, chart: r.chart, chartUrl: r.chart_url, latencyMs: r.latency_ms, tools: r.tools_used, attempts: r.sql_attempts,
})

export const fromHistory = (h: HistoryItem): Answer => ({
  requestId: h.request_id, engine: h.engine, question: h.question, answer: h.answer, status: h.status, sql: h.sql_text, dataPeriod: h.data_period, coverage: null,
  columns: h.result?.columns ?? [], rows: h.result?.rows ?? [], rowCount: h.row_count, chart: h.chart, chartUrl: null, latencyMs: h.latency_ms, tools: [], attempts: null,
})

const FB_KEY = 'insightflow.feedback'
type Vote = 'up' | 'down'
const readFb = (): Record<string, Vote> => { try { return JSON.parse(localStorage.getItem(FB_KEY) ?? '{}') } catch { return {} } }

/** CSV with formula-injection guard (cells starting with = + - @ are prefixed with an apostrophe). */
function toCsv(columns: string[], rows: (string | number | null)[][]): string {
  const cell = (v: string | number | null) => {
    if (v === null) return ''
    let x = String(v)
    if (typeof v === 'string' && /^[=+\-@\t\r]/.test(x)) x = `'${x}`
    return /[",\n\r]/.test(x) ? `"${x.replace(/"/g, '""')}"` : x
  }
  return [columns.map(cell).join(','), ...rows.map((r) => r.map(cell).join(','))].join('\r\n')
}
function downloadCsv(a: Answer) {
  const blob = new Blob(['\ufeff' + toCsv(a.columns, a.rows)], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const el = document.createElement('a')
  el.href = url
  el.download = `insightflow-${(a.requestId ?? 'result').slice(0, 12)}.csv`
  el.click()
  URL.revokeObjectURL(url)
}

/** Steps reconstructed from fields the API really returned (no timings are invented). */
function ExecutionTrace({ a }: { a: Answer }) {
  const { t } = useI18n()
  const blocked = a.status === 'blocked'
  const steps: { label: string; detail?: string; tone: 'ok' | 'bad' | 'warn' }[] = [
    { label: t('trace.precheck'), detail: blocked ? t('trace.precheckBlocked') : t('trace.precheckPass'), tone: blocked ? 'bad' : 'ok' },
  ]
  if (!blocked) {
    if (a.tools.length) steps.push({ label: t('trace.tools'), detail: a.tools.join(', '), tone: 'ok' })
    if (a.attempts && a.attempts.total > 0) steps.push({ label: t('trace.sql'), detail: t('chat.sqlAttempts', { total: a.attempts.total, failed: a.attempts.failed }), tone: a.attempts.blocked ? 'bad' : a.attempts.failed ? 'warn' : 'ok' })
    if (a.sql) steps.push({ label: t('trace.exec'), detail: t('trace.execDetail', { rows: a.rowCount }), tone: 'ok' })
    steps.push({ label: t('trace.answer'), detail: a.latencyMs !== null ? `${a.latencyMs} ms` : undefined, tone: a.status === 'ok' ? 'ok' : 'warn' })
  }
  const dot = { ok: 'bg-ok', bad: 'bg-crit', warn: 'bg-warn' }
  return (
    <div>
      <ol className="space-y-2.5 border-s border-line ps-4">
        {steps.map((s, i) => (
          <li key={i} className="relative text-sm">
            <span className={`absolute -start-[21px] top-1.5 h-2 w-2 rounded-full ${dot[s.tone]}`} />
            <span className="font-medium text-slate-200">{s.label}</span>
            {s.detail && <span className="ms-2 text-xs text-muted" dir="auto">{s.detail}</span>}
          </li>
        ))}
      </ol>
      <p className="mt-3 text-[11px] text-muted">{t('trace.note', { engine: a.engine ?? 'n/a' })}</p>
    </div>
  )
}

function Feedback({ a }: { a: Answer }) {
  const { t } = useI18n()
  const id = a.requestId ?? a.question
  const [vote, setVote] = useState<Vote | undefined>(() => readFb()[id])
  const set = (v: Vote) => {
    const next = vote === v ? undefined : v
    const all = readFb()
    if (next) all[id] = next
    else delete all[id]
    try { localStorage.setItem(FB_KEY, JSON.stringify(all)) } catch { /* storage full or blocked */ }
    setVote(next)
  }
  return (
    <div className="flex items-center gap-1" title={t('chat.feedbackHint')}>
      <button onClick={() => set('up')} aria-pressed={vote === 'up'} aria-label={t('chat.helpful')} className={`rounded-md p-1.5 transition-colors ${vote === 'up' ? 'bg-ok/15 text-ok' : 'text-muted hover:bg-surface hover:text-fg'}`}><ThumbsUp className="h-3.5 w-3.5" /></button>
      <button onClick={() => set('down')} aria-pressed={vote === 'down'} aria-label={t('chat.notHelpful')} className={`rounded-md p-1.5 transition-colors ${vote === 'down' ? 'bg-crit/15 text-crit' : 'text-muted hover:bg-surface hover:text-fg'}`}><ThumbsDown className="h-3.5 w-3.5" /></button>
    </div>
  )
}

export function AnswerCard({ a }: { a: Answer }) {
  const { t } = useI18n()
  const blocked = a.status === 'blocked'
  const unavailable = a.status === 'llm_unavailable'
  const failed = a.status === 'error'
  const period = a.dataPeriod ?? a.coverage

  return (
    <div className="glass animate-fadeUp space-y-4 p-5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="grid h-7 w-7 place-items-center rounded-lg bg-primary"><Bot className="h-4 w-4 text-on-primary" /></span>
        <span className="text-sm font-semibold text-fg">{t('chat.assistant')}</span>
        {blocked && <Badge tone="red"><ShieldAlert className="h-3 w-3" /> {t('chat.blocked')}</Badge>}
        {unavailable && <Badge tone="amber"><TriangleAlert className="h-3 w-3" /> {t('chat.llmUnavailable')}</Badge>}
        {failed && <Badge tone="red">{t('chat.error')}</Badge>}
        {a.status === 'ok' && <Badge tone="green">{t('chat.answered')}</Badge>}
        {period && (
          <Badge tone="cyan">
            <CalendarRange className="h-3 w-3" />
            <span>{a.dataPeriod ? t('chat.dataPeriod') : t('chat.coverage')}:</span>
            <span className="num">{dateShort(period.start)} - {dateShort(period.end)}</span>
          </Badge>
        )}
        {blocked && <Badge tone="red"><ShieldAlert className="h-3 w-3" /> {t('chat.notExecuted')}</Badge>}
        <span className="ms-auto flex items-center gap-3 text-xs text-muted">
          {a.status === 'ok' && a.sql && <span className="inline-flex items-center gap-1 text-emerald-300"><ShieldCheck className="h-3.5 w-3.5" /> {t('chat.secured')}</span>}
          {a.latencyMs !== null && <span className="inline-flex items-center gap-1"><Clock className="h-3.5 w-3.5" /> <span className="num">{a.latencyMs} ms</span></span>}
        </span>
      </div>

      {blocked ? (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3"><Markdown text={a.answer} /></div>
      ) : unavailable ? (
        <div className="flex gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
          <div className="min-w-0 flex-1 text-amber-50/90"><Markdown text={a.answer} /></div>
        </div>
      ) : (
        <Markdown text={a.answer} />
      )}

      {a.chart && a.chart.data.length > 0 && (
        <div className="rounded-2xl border border-line/70 bg-card/40 p-4">
          <div className="mb-3 flex items-center gap-2 text-sm font-medium text-fg"><BarChart3 className="h-4 w-4 text-primary" /> {t('chat.chart')}</div>
          <ChatChart spec={a.chart} />
        </div>
      )}
      {!a.chart && a.chartUrl && <img src={a.chartUrl} alt={t('chat.chart')} className="max-h-72 rounded-xl border border-line" />}

      {a.sql && (
        <Collapsible title={t('chat.sql')} icon={<Terminal className="h-4 w-4 text-cyan" />} right={<CopyButton text={a.sql} />} preview={<pre dir="ltr" className="line-clamp-2 whitespace-pre-wrap break-words font-mono text-xs text-cyan-200">{a.sql}</pre>}>
          <pre dir="ltr" className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-surface/60 p-3 font-mono text-xs leading-relaxed text-fg">{a.sql}</pre>
        </Collapsible>
      )}
      {a.columns.length > 0 && (
        <Collapsible title={t('chat.resultTable')} icon={<Table2 className="h-4 w-4 text-brand-purple" />} right={<span className="flex items-center gap-2"><span className="num text-xs text-muted">{a.rowCount} {t('chat.rows')}</span><button onClick={() => downloadCsv(a)} className="btn-ghost !px-2 !py-1 text-xs" aria-label={t('chat.exportCsv')}><Download className="h-3.5 w-3.5" /> CSV</button></span>}>
          <ResultTable columns={a.columns} rows={a.rows} rowCount={a.rowCount} />
        </Collapsible>
      )}
      {(a.tools.length > 0 || (a.attempts && a.attempts.total > 0)) && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          {a.tools.map((tool) => <Badge key={tool} tone="purple"><Wrench className="h-3 w-3" /> {tool}</Badge>)}
          {a.attempts && a.attempts.total > 0 && (
            <Badge tone={a.attempts.blocked ? 'red' : a.attempts.failed ? 'amber' : 'slate'}>
              <Database className="h-3 w-3" /> {t('chat.sqlAttempts', { total: a.attempts.total, failed: a.attempts.failed })}
            </Badge>
          )}
        </div>
      )}
      <Collapsible title={t('trace.title')} icon={<ListTree className="h-4 w-4 text-primary" />} right={<CheckCircle2 className="h-3.5 w-3.5 text-muted" />}>
        <ExecutionTrace a={a} />
      </Collapsible>
      <div className="flex items-center justify-between border-t border-line pt-2 text-xs text-muted">
        <span>{t('chat.feedbackAsk')}</span>
        <Feedback a={a} />
      </div>
    </div>
  )
}
