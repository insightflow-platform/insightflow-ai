import { cn } from '../../lib/cn'

export type Status = 'green' | 'amber' | 'red' | 'gray'
const colors: Record<Status, string> = { green: 'bg-ok', amber: 'bg-warn', red: 'bg-crit', gray: 'bg-slate-500' }

/** Health dot. `gray` means unconfigured/unknown, never "fine". */
export function StatusDot({ status, pulse, className, label }: { status: Status; pulse?: boolean; className?: string; label?: string }) {
  return <span role={label ? 'img' : undefined} aria-label={label} className={cn('inline-block h-2 w-2 shrink-0 rounded-full', colors[status], pulse && 'animate-pulseDot', className)} />
}
