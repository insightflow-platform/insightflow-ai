import { forwardRef, type InputHTMLAttributes } from 'react'
import { cn } from '../../lib/cn'

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input({ className, ...rest }, ref) {
  return <input ref={ref} className={cn('h-9 w-full rounded-lg border border-line bg-bg/60 px-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-primary/70 focus:outline-none focus:ring-1 focus:ring-primary/40 disabled:opacity-50', className)} {...rest} />
})
