import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

export const tones = {
  slate: 'bg-surface/60 text-slate-300 border-line',
  blue: 'bg-primary/10 text-blue-300 border-primary/30',
  purple: 'bg-purple/10 text-purple-300 border-purple/30',
  cyan: 'bg-cyan/10 text-cyan-300 border-cyan/30',
  green: 'bg-ok/10 text-emerald-300 border-ok/30',
  amber: 'bg-warn/10 text-amber-300 border-warn/30',
  red: 'bg-crit/10 text-rose-300 border-crit/30',
} as const
export type Tone = keyof typeof tones

export function Badge({ tone = 'slate', children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium', tones[tone], className)}>{children}</span>
}
