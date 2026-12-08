import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth, useI18n } from '../../context'
import { cn } from '../../lib/cn'
import { Logo } from '../Logo'
import { ThemeToggle } from '../ThemeToggle'

const LINKS = [['system', 'l4.nav.system'], ['data', 'l4.nav.data'], ['automations', 'l4.nav.n8n'], ['ask', 'l4.nav.ask']] as const

export function LandingNav() {
  const { t, lang, setLang } = useI18n()
  const { user } = useAuth()
  const [scrolled, setScrolled] = useState(false)
  useEffect(() => {
    const f = () => setScrolled(window.scrollY > 8)
    f()
    window.addEventListener('scroll', f, { passive: true })
    return () => window.removeEventListener('scroll', f)
  }, [])
  return (
    <header className="fixed inset-x-0 top-0 z-40 px-3 pt-3">
      <div
        className={cn(
          'mx-auto flex h-14 max-w-[1240px] items-center gap-4 rounded-full border px-3 ps-4 transition-[background-color,border-color,box-shadow,backdrop-filter] duration-500',
          scrolled ? 'border-line/70 bg-[rgb(var(--glass)/calc(var(--glass-a)+0.15))] shadow-float backdrop-blur-2xl backdrop-saturate-150' : 'border-transparent',
        )}
      >
        <Link to="/" className="shrink-0 whitespace-nowrap rounded-full" aria-label="InsightFlow AI"><span className="block max-sm:[&_span[dir=ltr]]:hidden"><Logo /></span></Link>
        <nav className="mx-auto hidden items-center gap-1 md:flex">
          {LINKS.map(([id, k]) => (
            <a key={id} href={`#${id}`} className="rounded-full px-3.5 py-1.5 text-[14px] text-muted transition-colors duration-200 hover:bg-card/60 hover:text-fg">{t(k)}</a>
          ))}
        </nav>
        <div className="ms-auto flex items-center gap-2 md:ms-0">
          <ThemeToggle />
          <button type="button" onClick={() => setLang(lang === 'en' ? 'ar' : 'en')} aria-label={t('layout.language')}
            className="grid h-9 min-w-9 place-items-center rounded-full border border-line bg-card/60 px-2.5 text-[14px] font-medium text-fg backdrop-blur transition-colors hover:bg-surface">
            {lang === 'en' ? 'ع' : 'EN'}
          </button>
          <Link to={user ? '/app' : '/login'} className="btn-primary h-9 whitespace-nowrap px-4">{user ? t('l4.openApp') : t('l4.signin')}</Link>
        </div>
      </div>
    </header>
  )
}
