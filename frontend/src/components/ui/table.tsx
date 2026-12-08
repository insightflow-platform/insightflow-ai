import { useMemo, useState, type ReactNode } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { cn } from '../../lib/cn'
import { Button } from './button'
import { EmptyState } from './empty-state'

/** Scroll wrapper around a raw <table>; use with the .th/.td classes. */
export function Table({ children, maxHeight }: { children: ReactNode; maxHeight?: string }) {
  return (
    <div className={cn('overflow-auto', maxHeight)}>
      <table className="w-full min-w-max border-collapse [&_thead_th]:border-b [&_thead_th]:border-line [&_thead_th]:pb-2.5 [&_tbody_tr:hover]:bg-surface/40 [&_tbody_tr]:transition-colors">{children}</table>
    </div>
  )
}

export interface Column<T> {
  key: string
  header: ReactNode
  cell: (row: T) => ReactNode
  align?: 'start' | 'end'
  className?: string
}

/** Client-side paginated table. */
export function DataTable<T>({ columns, rows, pageSize = 10, rowKey, empty, labels }: {
  columns: Column<T>[]
  rows: T[]
  pageSize?: number
  rowKey: (row: T, i: number) => string | number
  empty?: ReactNode
  labels?: { prev: string; next: string; of: (from: number, to: number, total: number) => string }
}) {
  const [page, setPage] = useState(0)
  const pages = Math.max(1, Math.ceil(rows.length / pageSize))
  const cur = Math.min(page, pages - 1)
  const slice = useMemo(() => rows.slice(cur * pageSize, cur * pageSize + pageSize), [rows, cur, pageSize])
  const l = labels ?? { prev: 'Previous page', next: 'Next page', of: (a: number, b: number, c: number) => `${a}-${b} / ${c}` }
  if (rows.length === 0) return <>{empty ?? <EmptyState title="No data" />}</>
  return (
    <div>
      <Table>
        <thead>
          <tr>{columns.map((c) => <th key={c.key} className={cn('th', c.align === 'end' && 'text-end', c.className)}>{c.header}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line/60">
          {slice.map((r, i) => (
            <tr key={rowKey(r, cur * pageSize + i)} className="transition-colors hover:bg-surface/40">
              {columns.map((c) => <td key={c.key} className={cn('td', c.align === 'end' && 'text-end', c.className)}>{c.cell(r)}</td>)}
            </tr>
          ))}
        </tbody>
      </Table>
      {pages > 1 && (
        <div className="mt-3 flex items-center justify-between gap-2 text-xs text-muted">
          <span className="num">{l.of(cur * pageSize + 1, Math.min(rows.length, (cur + 1) * pageSize), rows.length)}</span>
          <div className="flex gap-1">
            <Button size="icon" variant="outline" className="h-8 w-8" disabled={cur === 0} onClick={() => setPage(cur - 1)} aria-label={l.prev}><ChevronLeft className="h-4 w-4 rtl:rotate-180" /></Button>
            <Button size="icon" variant="outline" className="h-8 w-8" disabled={cur >= pages - 1} onClick={() => setPage(cur + 1)} aria-label={l.next}><ChevronRight className="h-4 w-4 rtl:rotate-180" /></Button>
          </div>
        </div>
      )}
    </div>
  )
}
