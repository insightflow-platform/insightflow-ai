import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { WifiOff } from 'lucide-react'
import { API_STATUS_EVENT, isApiReachable } from '../api'
import { useI18n } from '../context'

export function OfflineBanner() {
  const { t } = useI18n()
  const [online, setOnline] = useState(navigator.onLine)
  const [reachable, setReachable] = useState(isApiReachable())
  useEffect(() => {
    const on = () => setOnline(true)
    const off = () => setOnline(false)
    const api = (e: Event) => setReachable((e as CustomEvent<boolean>).detail)
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    window.addEventListener(API_STATUS_EVENT, api)
    return () => {
      window.removeEventListener('online', on)
      window.removeEventListener('offline', off)
      window.removeEventListener(API_STATUS_EVENT, api)
    }
  }, [])
  const show = !online || !reachable
  return (
    <AnimatePresence>
      {show && (
        <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden" role="status">
          <div className="flex items-center justify-center gap-2 border-b border-warn/30 bg-warn/10 px-4 py-2 text-xs text-amber-200">
            <WifiOff className="h-3.5 w-3.5 shrink-0" />
            {online ? t('err.apiDown') : t('err.offline')}
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
