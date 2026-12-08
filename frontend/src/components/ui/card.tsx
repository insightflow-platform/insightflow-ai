import type { ReactNode } from 'react'
import { motion } from 'framer-motion'
import { cn } from '../../lib/cn'
import { ErrorBoundary } from '../ErrorBoundary'

/** Panel with optional header. API is a superset of the v1 Card so legacy pages keep working. */
export function Card({ title, subtitle, action, children, className, bodyClass, interactive }: {
  title?: ReactNode
  subtitle?: ReactNode
  action?: ReactNode
  children?: ReactNode
  className?: string
  bodyClass?: string
  interactive?: boolean
}) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 6 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.15 }}
      transition={{ duration: 0.25, ease: 'easeOut' }}
      className={cn('glass', interactive && 'transition-colors hover:border-primary/40', className)}
    >
      {(title || action) && (
        <header className="flex flex-wrap items-start justify-between gap-2 px-5 pt-5">
          <div className="min-w-0">
            {title && <h3 className="text-[15px] font-semibold tracking-[-0.01em] text-fg">{title}</h3>}
            {subtitle && <p className="mt-0.5 text-[13px] text-muted">{subtitle}</p>}
          </div>
          {action}
        </header>
      )}
      <div className={cn('p-5', title ? 'pt-4' : '', bodyClass)}>
        <ErrorBoundary scope="widget" name={typeof title === 'string' ? title : ''}>{children}</ErrorBoundary>
      </div>
    </motion.section>
  )
}
