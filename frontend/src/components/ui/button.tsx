import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { motion } from 'framer-motion'
import { Loader2 } from 'lucide-react'
import { cn } from '../../lib/cn'

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'outline'
type Size = 'sm' | 'md' | 'lg' | 'icon'

const variants: Record<Variant, string> = {
  primary: 'bg-primary text-on-primary shadow-sm shadow-primary/30 hover:brightness-110',
  secondary: 'bg-card/70 text-slate-100 border border-line backdrop-blur hover:bg-surface',
  outline: 'border border-line bg-transparent text-slate-200 hover:bg-surface/60',
  ghost: 'bg-transparent text-slate-300 hover:bg-surface/60 hover:text-fg',
  danger: 'border border-crit/30 bg-crit/10 text-rose-300 hover:bg-crit/20',
}
const sizes: Record<Size, string> = { sm: 'h-8 px-3.5 text-xs', md: 'h-9 px-4 text-sm', lg: 'h-12 px-6 text-[15px]', icon: 'h-9 w-9 p-0' }

export interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onDrag' | 'onDragStart' | 'onDragEnd' | 'onAnimationStart'> {
  variant?: Variant
  size?: Size
  loading?: boolean
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button({ variant = 'secondary', size = 'md', loading, className, children, disabled, ...rest }, ref) {
  return (
    <motion.button
      ref={ref}
      whileTap={{ scale: disabled || loading ? 1 : 0.97 }}
      className={cn('inline-flex shrink-0 items-center justify-center gap-2 rounded-full font-medium transition-[background-color,color,filter,box-shadow] focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/60 disabled:cursor-not-allowed disabled:opacity-50', variants[variant], sizes[size], className)}
      disabled={disabled || loading}
      {...rest}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </motion.button>
  )
})
