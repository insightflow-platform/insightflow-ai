import { useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import { api } from '../api'
import { useI18n } from '../context'
import { dateTime, num } from '../format'
import { useApi } from '../hooks'
import type { AuditResponse } from '../types'
import { Badge, Card, Empty, ErrorBanner, Select, Skeleton, Table, type Tone } from './legacy'

const tone = (s: string): Tone => (s === 'ok' ? 'green' : s === 'blocked' || s === 'error' ? 'red' : s === 'timeout' || s === 'retry_limit' ? 'amber' : 'slate')

export function AuditLog() {
  const { t, td } = useI18n()
  const [status, setStatus] = useState('')
  const { data, loading, error, reload } = useApi(() => api.get<AuditResponse>('/audit', { limit: 100, status: status || undefined }), [status])
  const stats = data?.stats ?? {}

  return (
    <Card
      title={t('audit.title')}
      subtitle={t('audit.subtitle')}
      action={
        <Select value={status} onChange={setStatus} className="w-44">
          <option value="">{t('audit.allStatuses')}</option>
          {Object.keys(stats).map((s) => <option key={s} value={s}>{td('audit', s)}</option>)}
        </Select>
      }
    >
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {Object.keys(stats).length > 0 && (
        <div className="mb-4 flex flex-wrap gap-2">
          {Object.entries(stats).map(([s, n]) => (
            <button key={s} onClick={() => setStatus(status === s ? '' : s)} className={status === s ? 'ring-1 ring-fg/40 rounded-full' : ''}>
              <Badge tone={tone(s)}>{td('audit', s)} <span className="num font-bold">{num(n)}</span></Badge>
            </button>
          ))}
        </div>
      )}
      {loading && !data ? (
        <div className="space-y-2">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-10" />)}</div>
      ) : data && data.items.length === 0 ? (
        <Empty title={t('audit.empty')} icon={<ShieldCheck className="h-8 w-8" />} />
      ) : (
        data && (
          <Table maxHeight="max-h-[560px]">
            <thead className="sticky top-0 z-10 bg-card backdrop-blur">
              <tr>
                <th className="th">{t('audit.time')}</th><th className="th">{t('audit.user')}</th><th className="th">{t('audit.channel')}</th>
                <th className="th">{t('audit.status')}</th><th className="th">{t('audit.statement')}</th><th className="th">{t('audit.reason')}</th>
                <th className="th text-end">{t('chat.rows')}</th><th className="th text-end">ms</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60">
              {data.items.map((a) => (
                <tr key={a.audit_id} className="align-top hover:bg-surface/50">
                  <td className="td num whitespace-nowrap text-slate-400">{dateTime(a.created_at)}</td>
                  <td className="td">{a.user_id}</td>
                  <td className="td text-slate-400">{a.channel}</td>
                  <td className="td"><Badge tone={tone(a.status)}>{td('audit', a.status)}</Badge></td>
                  <td className="td max-w-[26rem]">
                    {a.question && <div className="truncate text-slate-200" title={a.question}>{a.question}</div>}
                    {a.sql_text && <div dir="ltr" className="truncate font-mono text-xs text-muted" title={a.sql_text}>{a.sql_text}</div>}
                  </td>
                  <td className="td max-w-[16rem] truncate text-slate-400" title={a.block_reason ?? a.error_message ?? ''}>{a.block_reason ?? a.error_message ?? '-'}</td>
                  <td className="td num text-end">{a.row_count ?? '-'}</td>
                  <td className="td num text-end">{a.duration_ms ?? '-'}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )
      )}
    </Card>
  )
}
