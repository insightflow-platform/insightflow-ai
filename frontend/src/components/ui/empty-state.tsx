import type { ReactNode } from 'react'
import { Inbox } from 'lucide-react'
import { cn } from '../../lib/cn'

export function EmptyState({ title, hint, icon, action, className }: { title: string; hint?: string; icon?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-2 px-4 py-10 text-center', className)}>
      <div className="grid h-12 w-12 place-items-center rounded-2xl bg-surface/70 text-muted">{icon ?? <Inbox className="h-6 w-6" />}</div>
      <p className="text-sm font-medium text-fg">{title}</p>
      {hint && <p className="max-w-md text-xs text-muted">{hint}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}
