import { useI18n } from '../context'
import { num } from '../format'
import { Table } from './legacy'

const MAX_ROWS = 100

export function ResultTable({ columns, rows, rowCount }: { columns: string[]; rows: (string | number | null)[][]; rowCount: number }) {
  const { t } = useI18n()
  const shown = rows.slice(0, MAX_ROWS)
  return (
    <div>
      <Table maxHeight="max-h-80">
        <thead className="sticky top-0 z-10 bg-card backdrop-blur">
          <tr>{columns.map((c) => <th key={c} className="th whitespace-nowrap">{c}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line/60">
          {shown.map((r, i) => (
            <tr key={i} className="hover:bg-surface/50">
              {r.map((v, j) => (
                <td key={j} className={`td whitespace-nowrap ${typeof v === 'number' ? 'num text-end' : ''}`}>
                  {v === null ? <span className="text-muted">null</span> : typeof v === 'number' ? (Number.isInteger(v) ? num(v) : num(v, 2)) : String(v)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </Table>
      <p className="mt-2 text-xs text-muted">
        {rowCount > shown.length ? t('chat.rowsShown', { shown: shown.length, total: rowCount }) : t('chat.rowsTotal', { total: rowCount })}
      </p>
    </div>
  )
}
