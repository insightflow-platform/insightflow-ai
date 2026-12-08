import { forwardRef, type ComponentPropsWithoutRef, type ElementRef, type ReactNode } from 'react'
import * as D from '@radix-ui/react-dialog'
import { X } from 'lucide-react'
import { cn } from '../../lib/cn'

export const Dialog = D.Root
export const DialogTrigger = D.Trigger
export const DialogClose = D.Close
export const DialogTitle = forwardRef<ElementRef<typeof D.Title>, ComponentPropsWithoutRef<typeof D.Title>>(function DialogTitle({ className, ...p }, ref) {
  return <D.Title ref={ref} className={cn('text-base font-semibold text-fg', className)} {...p} />
})
export const DialogDescription = forwardRef<ElementRef<typeof D.Description>, ComponentPropsWithoutRef<typeof D.Description>>(function DialogDescription({ className, ...p }, ref) {
  return <D.Description ref={ref} className={cn('mt-1 text-sm text-muted', className)} {...p} />
})

export const DialogContent = forwardRef<ElementRef<typeof D.Content>, ComponentPropsWithoutRef<typeof D.Content> & { closeLabel?: string; children?: ReactNode }>(function DialogContent({ className, children, closeLabel = 'Close', ...p }, ref) {
  return (
    <D.Portal>
      <D.Overlay className="fixed inset-0 z-50 bg-bg/60 backdrop-blur-sm data-[state=open]:animate-fadeUp" />
      <D.Content ref={ref} className={cn('fixed start-1/2 top-1/2 z-50 w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 glass-strong p-5 focus:outline-none rtl:translate-x-1/2', className)} {...p}>
        {children}
        <D.Close className="absolute end-3 top-3 rounded-md p-1 text-muted hover:bg-surface hover:text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/60" aria-label={closeLabel}>
          <X className="h-4 w-4" />
        </D.Close>
      </D.Content>
    </D.Portal>
  )
})
