import { useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { Languages, Lock, User } from 'lucide-react'
import { ApiError, EXPIRED_KEY } from '../api'
import { motion } from 'framer-motion'
import { Logo, LogoMark } from '../components/Logo'
import { ThemeToggle } from '../components/ThemeToggle'
import { Spinner, useFriendly } from '../components/legacy'
import { useAuth, useI18n } from '../context'

export default function Login() {
  const { t, lang, setLang } = useI18n()
  const { user, login } = useAuth()
  const friendly = useFriendly()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const loc = useLocation()
  const from = (loc.state as { from?: string } | null)?.from
  const [expired] = useState(() => { const e = sessionStorage.getItem(EXPIRED_KEY) === '1'; sessionStorage.removeItem(EXPIRED_KEY); return e })
  const [error, setError] = useState<string | null>(null)

  if (user) return <Navigate to={from && from.startsWith('/') ? from : '/app'} replace />

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(username.trim(), password)
    } catch (err) {
      if (err instanceof ApiError && err.status === 0) setError(t('err.network'))
      else if (err instanceof ApiError && (err.status === 401 || err.status === 400)) setError(t('login.invalid'))
      else setError(friendly((err as Error).message))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="relative grid min-h-screen grid-rows-[auto_1fr]">
      <header className="mx-auto flex w-full max-w-6xl items-center gap-2 px-5 py-4">
        <Link to="/" aria-label={t('login.home')}><Logo /></Link>
        <div className="ms-auto flex items-center gap-2">
          <ThemeToggle />
          <button className="btn-ghost !h-9 !px-3" onClick={() => setLang(lang === 'en' ? 'ar' : 'en')} aria-label={t('layout.language')}>
            <Languages className="h-4 w-4" /> {lang === 'en' ? 'عربي' : 'EN'}
          </button>
        </div>
      </header>
      <main className="grid place-items-center px-4 pb-16">
        <motion.div initial={{ opacity: 0, y: 16, filter: 'blur(6px)' }} animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }} transition={{ duration: 0.7, ease: [0.16, 1, 0.3, 1] }} className="w-full max-w-[420px]">
          <div className="relative mx-auto mb-8 grid h-20 w-20 place-items-center">
            <motion.span aria-hidden className="absolute inset-0 rounded-[28px] bg-primary/30 blur-2xl" animate={{ opacity: [0.5, 0.9, 0.5], scale: [0.95, 1.08, 0.95] }} transition={{ duration: 5, repeat: Infinity, ease: 'easeInOut' }} />
            <span className="relative"><LogoMark size={64} /></span>
          </div>
          <form onSubmit={submit} className="glass-strong space-y-5 rounded-[28px] p-7 sm:p-8">
            <div className="text-center">
              <h1 className="text-2xl font-semibold tracking-[-0.03em] text-fg">{t('login.title')}</h1>
              <p className="mt-1.5 text-sm text-muted">{t('login.subtitle')}</p>
            </div>
            <label className="block">
              <span className="label">{t('login.username')}</span>
              <div className="relative">
                <User className="pointer-events-none absolute start-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                <input className="input !h-11 !rounded-2xl ps-10" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required autoFocus dir="ltr" />
              </div>
            </label>
            <label className="block">
              <span className="label">{t('login.password')}</span>
              <div className="relative">
                <Lock className="pointer-events-none absolute start-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                <input className="input !h-11 !rounded-2xl ps-10" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required dir="ltr" />
              </div>
            </label>
            {expired && !error && <div role="status" className="rounded-2xl border border-warn/30 bg-warn/10 px-3.5 py-2.5 text-sm text-amber-200">{t('login.expired')}</div>}
            {error && <div role="alert" className="rounded-2xl border border-crit/30 bg-crit/10 px-3.5 py-2.5 text-sm text-rose-200">{error}</div>}
            <button className="btn-primary h-11 w-full" disabled={busy || !username || !password}>
              {busy && <Spinner />} {t('login.submit')}
            </button>
          </form>
          <p className="mx-auto mt-6 max-w-xs text-center text-sm text-muted">{t('login.tagline')}</p>
          <p className="mt-3 text-center text-sm"><Link to="/" className="text-primary hover:underline">{t('login.home')}</Link></p>
        </motion.div>
      </main>
    </div>
  )
}
