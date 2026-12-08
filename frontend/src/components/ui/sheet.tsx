import { forwardRef, type ComponentPropsWithoutRef, type ElementRef, type ReactNode } from 'react'
import * as D from '@radix-ui/react-dialog'
import { X } from 'lucide-react'
import { cn } from '../../lib/cn'

/** Side panel built on Radix Dialog; slides in from the inline-end edge. */
export const Sheet = D.Root
export const SheetTrigger = D.Trigger
export const SheetClose = D.Close
export const SheetTitle = forwardRef<ElementRef<typeof D.Title>, ComponentPropsWithoutRef<typeof D.Title>>(function SheetTitle({ className, ...p }, ref) {
  return <D.Title ref={ref} className={cn('text-base font-semibold text-fg', className)} {...p} />
})
export const SheetDescription = D.Description

export const SheetContent = forwardRef<ElementRef<typeof D.Content>, ComponentPropsWithoutRef<typeof D.Content> & { closeLabel?: string; children?: ReactNode }>(function SheetContent({ className, children, closeLabel = 'Close', ...p }, ref) {
  return (
    <D.Portal>
      <D.Overlay className="fixed inset-0 z-50 bg-bg/60 backdrop-blur-sm" />
      <D.Content ref={ref} className={cn('fixed inset-y-0 end-0 z-50 flex w-full max-w-xl flex-col border-s border-line/70 bg-side/85 backdrop-blur-2xl shadow-float focus:outline-none', className)} {...p}>
        {children}
        <D.Close className="absolute end-3 top-3 rounded-md p-1 text-muted hover:bg-surface hover:text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/60" aria-label={closeLabel}>
          <X className="h-4 w-4" />
        </D.Close>
      </D.Content>
    </D.Portal>
  )
})
