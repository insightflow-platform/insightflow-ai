import type { ReactNode } from 'react'
import * as T from '@radix-ui/react-tooltip'

export const TooltipProvider = T.Provider

export function Tooltip({ content, children, side = 'top' }: { content: ReactNode; children: ReactNode; side?: 'top' | 'bottom' | 'left' | 'right' }) {
  return (
    <T.Root delayDuration={250}>
      <T.Trigger asChild>{children}</T.Trigger>
      <T.Portal>
        <T.Content side={side} sideOffset={6} className="z-[70] max-w-xs rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs text-slate-100 shadow-xl">
          {content}
          <T.Arrow className="fill-surface" />
        </T.Content>
      </T.Portal>
    </T.Root>
  )
}
