import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react'
import { cn } from '../../lib/cn'

type Kind = 'success' | 'error' | 'info' | 'warning'
interface ToastItem { id: number; kind: Kind; title: string; description?: string }
interface ToastApi { toast: (t: Omit<ToastItem, 'id'> & { duration?: number }) => void }

const Ctx = createContext<ToastApi>({ toast: () => {} })
export const useToast = () => useContext(Ctx)

const icons = { success: CheckCircle2, error: XCircle, info: Info, warning: AlertTriangle }
const colors = { success: 'text-ok', error: 'text-crit', info: 'text-primary', warning: 'text-warn' }

export function ToastProvider({ children, closeLabel = 'Dismiss' }: { children: ReactNode; closeLabel?: string }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const seq = useRef(0)
  const dismiss = useCallback((id: number) => setItems((p) => p.filter((x) => x.id !== id)), [])
  const toast = useCallback<ToastApi['toast']>(({ duration = 5000, ...t }) => {
    const id = ++seq.current
    setItems((p) => [...p.slice(-3), { ...t, id }])
    window.setTimeout(() => dismiss(id), duration)
  }, [dismiss])
  const value = useMemo(() => ({ toast }), [toast])
  return (
    <Ctx.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-4 end-4 z-[80] flex w-[calc(100%-2rem)] max-w-sm flex-col gap-2" aria-live="polite">
        <AnimatePresence initial={false}>
          {items.map((i) => {
            const Icon = icons[i.kind]
            return (
              <motion.div key={i.id} layout initial={{ opacity: 0, y: 12, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, scale: 0.95 }} transition={{ duration: 0.2 }}
                className="pointer-events-auto flex items-start gap-3 rounded-xl border border-line bg-card p-3 shadow-2xl">
                <Icon className={cn('mt-0.5 h-4 w-4 shrink-0', colors[i.kind])} />
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium text-fg">{i.title}</div>
                  {i.description && <div className="mt-0.5 break-words text-xs text-muted">{i.description}</div>}
                </div>
                <button onClick={() => dismiss(i.id)} className="rounded p-0.5 text-muted hover:text-fg" aria-label={closeLabel}><X className="h-3.5 w-3.5" /></button>
              </motion.div>
            )
          })}
        </AnimatePresence>
      </div>
    </Ctx.Provider>
  )
}
