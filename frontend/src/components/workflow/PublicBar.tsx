import { useEffect, useState } from 'react'
import { Link, NavLink } from 'react-router-dom'
import { Languages } from 'lucide-react'
import { useAuth, useI18n } from '../../context'
import { cn } from '../../lib/cn'
import { Logo } from '../Logo'
import { ThemeToggle } from '../ThemeToggle'

/** Glass top bar for the public workflow pages (no login needed). */
export function PublicBar() {
  const { t, lang, setLang } = useI18n()
  const { user } = useAuth()
  const [scrolled, setScrolled] = useState(false)
  useEffect(() => {
    const on = () => setScrolled(window.scrollY > 8)
    on()
    window.addEventListener('scroll', on, { passive: true })
    return () => window.removeEventListener('scroll', on)
  }, [])
  return (
    <header className="fixed inset-x-0 top-0 z-40 px-3 pt-3 sm:px-5">
      <div className={cn('mx-auto flex h-14 max-w-7xl items-center gap-3 rounded-full border px-2.5 ps-4 transition-[background-color,border-color,box-shadow] duration-300',
        scrolled ? 'glass-strong !rounded-full border-line/80' : 'border-transparent bg-transparent')}>
        <Link to="/" aria-label={t('wf.bar.home')} className="shrink-0 rounded-full"><Logo /></Link>
        <nav className="ms-4 hidden items-center gap-1 text-[14px] md:flex">
          <Link to="/" className="rounded-full px-3 py-1.5 text-muted transition-colors hover:text-fg">{t('wf.bar.site')}</Link>
          <NavLink to="/workflows" end className={({ isActive }) => cn('rounded-full px-3 py-1.5 transition-colors', isActive ? 'bg-fg/[0.06] text-fg' : 'text-muted hover:text-fg')}>{t('wf.bar.workflows')}</NavLink>
        </nav>
        <div className="ms-auto flex items-center gap-1.5 sm:gap-2">
          <ThemeToggle />
          <button type="button" className="btn-ghost !h-9 !px-3" onClick={() => setLang(lang === 'en' ? 'ar' : 'en')} aria-label={t('layout.language')}>
            <Languages className="h-4 w-4" /><span className="hidden sm:inline">{lang === 'en' ? 'عربي' : 'English'}</span>
          </button>
          <Link to={user ? '/app' : '/login'} className="btn-primary !h-9 whitespace-nowrap">{user ? t('wf.bar.open') : t('wf.bar.signin')}</Link>
        </div>
      </div>
    </header>
  )
}
