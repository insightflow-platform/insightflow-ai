import { forwardRef, type ComponentPropsWithoutRef, type ElementRef } from 'react'
import * as T from '@radix-ui/react-tabs'
import { cn } from '../../lib/cn'

export const Tabs = T.Root
export const TabsList = forwardRef<ElementRef<typeof T.List>, ComponentPropsWithoutRef<typeof T.List>>(function TabsList({ className, ...p }, ref) {
  return <T.List ref={ref} className={cn('inline-flex items-center gap-1 rounded-full bg-surface/80 p-1', className)} {...p} />
})
export const TabsTrigger = forwardRef<ElementRef<typeof T.Trigger>, ComponentPropsWithoutRef<typeof T.Trigger>>(function TabsTrigger({ className, ...p }, ref) {
  return <T.Trigger ref={ref} className={cn('inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium text-muted transition-colors hover:text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/60 data-[state=active]:bg-card data-[state=active]:text-fg data-[state=active]:shadow-sm', className)} {...p} />
})
export const TabsContent = forwardRef<ElementRef<typeof T.Content>, ComponentPropsWithoutRef<typeof T.Content>>(function TabsContent({ className, ...p }, ref) {
  return <T.Content ref={ref} className={cn('mt-4 focus:outline-none', className)} {...p} />
})
