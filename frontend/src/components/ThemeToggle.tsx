import { AnimatePresence, motion } from 'framer-motion'
import { Moon, Sun } from 'lucide-react'
import { useI18n, useTheme } from '../context'
import { cn } from '../lib/cn'

/** Round glass switch between light and dark; the icon rotates through. */
export function ThemeToggle({ className }: { className?: string }) {
  const { theme, toggle } = useTheme()
  const { lang } = useI18n()
  const label = lang === 'ar' ? (theme === 'dark' ? 'الوضع الفاتح' : 'الوضع الداكن') : theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'
  return (
    <button type="button" onClick={toggle} aria-label={label} title={label}
      className={cn('relative grid h-9 w-9 shrink-0 place-items-center overflow-hidden rounded-full border border-line bg-card/60 text-slate-300 backdrop-blur transition-colors hover:bg-surface hover:text-fg', className)}>
      <AnimatePresence initial={false} mode="wait">
        <motion.span key={theme} initial={{ rotate: -90, opacity: 0, scale: 0.6 }} animate={{ rotate: 0, opacity: 1, scale: 1 }} exit={{ rotate: 90, opacity: 0, scale: 0.6 }} transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}>
          {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </motion.span>
      </AnimatePresence>
    </button>
  )
}
