import { useEffect, useRef, useState, type ReactNode } from 'react'
import { motion } from 'framer-motion'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { ChevronDown, Languages, LogOut, Menu, PanelLeftClose, PanelLeftOpen, PlayCircle, Search, X } from 'lucide-react'
import { useAuth, useI18n, type Role } from '../context'
import { ALL_ITEMS, NAV } from '../nav'
import { cn } from '../lib/cn'
import { Badge, type Tone } from './ui/badge'
import { Tooltip, TooltipProvider } from './ui/tooltip'
import { CommandPalette } from './CommandPalette'
import { ErrorBoundary } from './ErrorBoundary'
import type { Key } from '../i18n'
import { Logo, LogoMark } from './Logo'
import { OfflineBanner } from './OfflineBanner'
import { Field } from './fx/Field'
import { ThemeToggle } from './ThemeToggle'
import { EmptyState } from './ui/empty-state'
import { ShieldAlert } from 'lucide-react'

const COLLAPSE_KEY = 'insightflow.sidebar'
const roleTone: Record<Role, Tone> = { viewer: 'slate', analyst: 'cyan', manager: 'purple', admin: 'amber' }

export function AppShell() {
  const { t, lang, setLang } = useI18n()
  const { user, logout, can } = useAuth()
  const [mobile, setMobile] = useState(false)
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === '1')
  const [menu, setMenu] = useState(false)
  const [palette, setPalette] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)
  const loc = useLocation()

  useEffect(() => setMobile(false), [loc.pathname])
  useEffect(() => localStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0'), [collapsed])
  useEffect(() => {
    const h = (e: MouseEvent) => menuRef.current && !menuRef.current.contains(e.target as Node) && setMenu(false)
    const k = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setPalette((p) => !p) } }
    document.addEventListener('mousedown', h)
    window.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', h); window.removeEventListener('keydown', k) }
  }, [])

  const current = [...ALL_ITEMS].sort((a, b) => b.to.length - a.to.length).find((n) => (n.to === '/app' ? loc.pathname === '/app' : loc.pathname.startsWith(n.to)))
  const allowed = !current || can(current.min)
  const role = (user?.role ?? 'viewer') as Role
  const wide = !collapsed

  const sidebar = (compact: boolean, scope = 'd') => (
    <>
      <div className={cn('flex h-14 items-center border-b border-line', compact ? 'justify-center px-2' : 'justify-between px-4')}>
        {compact ? <LogoMark size={28} /> : <Logo />}
        <button className="rounded-md p-1.5 text-muted hover:bg-surface hover:text-fg lg:hidden" onClick={() => setMobile(false)} aria-label={t('common.close')}><X className="h-4 w-4" /></button>
      </div>
      <nav className="flex-1 space-y-4 overflow-y-auto px-2 py-3" aria-label="Main">
        {NAV.map((g) => {
          const items = g.items.filter((i) => can(i.min))
          if (!items.length) return null
          return (
            <div key={g.key}>
              {!compact && <div className="mb-1 px-3 text-xs font-medium text-slate-500">{t(g.key)}</div>}
              {compact && <div className="mx-3 mb-1 border-t border-line/70" />}
              <div className="space-y-0.5">
                {items.map(({ to, key, icon: Icon }) => {
                  // className is a plain string (not NavLink's function form): the collapsed sidebar wraps links in a
                  // Radix tooltip trigger, whose Slot merges classNames as strings and mangled the function form.
                  const active = current?.to === to
                  const link = (
                    <NavLink key={to} to={to} end={to === '/app'} aria-label={t(key)} aria-current={active ? 'page' : undefined}
                      className={cn('group relative flex items-center gap-3 rounded-xl py-2 text-sm font-medium transition-colors', compact ? 'justify-center px-2' : 'px-3',
                        active ? 'text-fg' : 'text-muted hover:bg-surface/70 hover:text-fg')}>
                      {active && <motion.span layoutId={`nav-pill-${scope}`} className="nav-pill absolute inset-0 rounded-xl" transition={{ type: 'spring', stiffness: 420, damping: 34 }} />}
                      {active && <motion.span layoutId={`nav-bar-${scope}`} className="nav-bar absolute inset-y-2 start-0 w-[3px] rounded-full bg-primary" transition={{ type: 'spring', stiffness: 420, damping: 34 }} />}
                      <Icon className={cn('relative h-[17px] w-[17px] shrink-0 transition-transform duration-300 group-hover:scale-110', active && 'text-primary')} />
                      {!compact && <span className="relative truncate">{t(key)}</span>}
                    </NavLink>
                  )
                  return compact ? <Tooltip key={to} content={t(key)} side={lang === 'ar' ? 'left' : 'right'}>{link}</Tooltip> : link
                })}
              </div>
            </div>
          )
        })}
      </nav>
      <div className="border-t border-line p-2">
        <Link to="/demo" className={cn('flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-muted hover:bg-surface/60 hover:text-fg', compact && 'justify-center px-2')} aria-label={t('shell.demo')}>
          <PlayCircle className="h-4 w-4 shrink-0 text-cyan" />{!compact && t('shell.demo')}
        </Link>
      </div>
    </>
  )

  return (
    <TooltipProvider>
      <div className="min-h-screen">
        <Field />
        {mobile && <div className="fixed inset-0 z-30 bg-black/60 backdrop-blur-sm lg:hidden" onClick={() => setMobile(false)} />}
        <aside className={cn('fixed inset-y-0 start-0 z-40 hidden flex-col border-e border-line/70 bg-side/70 backdrop-blur-2xl backdrop-saturate-150 transition-[width] duration-200 lg:flex', wide ? 'w-64' : 'w-[68px]')}>{sidebar(!wide)}</aside>
        <aside className={cn('fixed inset-y-0 start-0 z-40 flex w-72 flex-col border-e border-line/70 bg-side/90 backdrop-blur-2xl transition-transform duration-200 lg:hidden', mobile ? 'translate-x-0' : '-translate-x-full rtl:translate-x-full')}>{sidebar(false, 'm')}</aside>

        <div className={cn('transition-[padding] duration-200', wide ? 'lg:ps-64' : 'lg:ps-[68px]')}>
          <OfflineBanner />
          <header className="sticky top-0 z-20 flex h-14 items-center gap-2 overflow-x-clip border-b border-line/70 bg-bg/60 px-3 backdrop-blur-2xl backdrop-saturate-150 sm:gap-3 sm:px-6">
            <button className="rounded-md p-2 text-muted hover:bg-surface hover:text-fg lg:hidden" onClick={() => setMobile(true)} aria-label="Menu"><Menu className="h-5 w-5" /></button>
            <button className="hidden rounded-md p-2 text-muted hover:bg-surface hover:text-fg lg:block" onClick={() => setCollapsed(!collapsed)} aria-label={t(collapsed ? 'shell.expand' : 'shell.collapse')}>
              {collapsed ? <PanelLeftOpen className="h-[18px] w-[18px] rtl:-scale-x-100" /> : <PanelLeftClose className="h-[18px] w-[18px] rtl:-scale-x-100" />}
            </button>
            <div className="hidden min-w-0 truncate text-sm font-medium text-slate-300 md:block">{current ? t(current.key) : ''}</div>
            <button onClick={() => setPalette(true)} className="mx-auto flex h-9 w-full min-w-0 max-w-md flex-1 items-center gap-2 rounded-full border border-line bg-card/60 px-4 text-sm text-muted backdrop-blur transition-colors hover:border-primary/40 hover:text-fg" aria-label={t('pal.placeholder')}>
              <Search className="h-4 w-4 shrink-0" />
              <span className="min-w-0 flex-1 truncate text-start">{t('pal.short')}</span>
              <kbd className="hidden rounded border border-line px-1.5 py-0.5 text-[10px] sm:block">Ctrl K</kbd>
            </button>
            <ThemeToggle />
            <button className="btn-ghost !h-9 !px-3" onClick={() => setLang(lang === 'en' ? 'ar' : 'en')} aria-label={t('layout.language')} title={t('layout.language')}>
              <Languages className="h-4 w-4" />
              <span className="font-semibold">{lang === 'en' ? 'عربي' : 'EN'}</span>
            </button>
            <div className="relative" ref={menuRef}>
              <button className="flex h-9 items-center gap-2 rounded-full border border-line bg-card/60 pe-2.5 ps-1 backdrop-blur hover:bg-surface" onClick={() => setMenu(!menu)} aria-expanded={menu} aria-label={t('shell.account')}>
                <span className="grid h-7 w-7 place-items-center rounded-full bg-primary text-xs font-semibold text-on-primary">{(user?.display_name ?? user?.username ?? '?').slice(0, 1).toUpperCase()}</span>
                <Badge tone={roleTone[role] ?? 'slate'} className="hidden !py-0 capitalize sm:inline-flex">{t(`role.${role}` as Key)}</Badge>
                <ChevronDown className="h-3.5 w-3.5 text-muted" />
              </button>
              {menu && (
                <div className="glass-strong absolute end-0 mt-2 w-60 p-1.5">
                  <div className="px-3 py-2">
                    <div className="text-sm font-medium text-white">{user?.display_name}</div>
                    <div className="mt-0.5 flex items-center gap-2 text-xs text-muted"><span dir="ltr">@{user?.username}</span><Badge tone={roleTone[role] ?? 'slate'} className="!py-0">{t(`role.${role}` as Key)}</Badge></div>
                  </div>
                  <button onClick={logout} className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm text-rose-300 hover:bg-crit/10"><LogOut className="h-4 w-4" /> {t('layout.logout')}</button>
                </div>
              )}
            </div>
          </header>
          <main className="mx-auto max-w-[1500px] p-4 sm:p-6">
            <ErrorBoundary scope="page" name={current ? current.to : 'page'} resetKey={loc.pathname}>
              {allowed ? <PageEnter k={loc.pathname}><Outlet /></PageEnter> : <EmptyState icon={<ShieldAlert className="h-6 w-6" />} title={t('shell.restricted')} hint={t('shell.restrictedHint', { role: t(`role.${current!.min}` as Key) })} />}
            </ErrorBoundary>
          </main>
        </div>
        <CommandPalette open={palette} onOpenChange={setPalette} />
      </div>
    </TooltipProvider>
  )
}

/**
 * Every page opens with a short rise. Cards above the fold follow one after another; cards further down rise as they
 * scroll into view. Hovered cards tilt toward the cursor with a spotlight under it.
 */
function PageEnter({ k, children }: { k: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const root = ref.current
    if (!root || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    let i = 0
    const rise = (el: HTMLElement, delay: number) => {
      el.style.opacity = ''
      el.classList.add('fx-seen')
      el.style.animation = `card-in .9s cubic-bezier(.16,1,.3,1) ${delay}ms both`
      // Drop the animation once done so its fill does not pin the transform (the tilt needs it).
      el.addEventListener('animationend', () => { el.style.animation = '' }, { once: true })
    }
    const io = new IntersectionObserver((es) => es.forEach((e) => {
      if (!e.isIntersecting || (e.intersectionRatio < 0.2 && e.intersectionRect.height < window.innerHeight * 0.3)) return
      io.unobserve(e.target); rise(e.target as HTMLElement, 0)
    }), { threshold: [0, 0.1, 0.2, 0.4], rootMargin: '0px 0px -6% 0px' })
    // Ambient card effects (travelling edge light, sheen) only run while a card is on screen.
    const live = new IntersectionObserver((es) => es.forEach((e) => e.target.classList.toggle('fx-live', e.isIntersecting)))
    let n = 0
    const tag = () => root.querySelectorAll<HTMLElement>('.glass, .glass-strong').forEach((el) => {
      if (el.dataset.rise) return
      el.dataset.rise = '1'
      el.style.setProperty('--d', `${-((n++ * 2.3) % 11)}s`)
      live.observe(el)
      // Anything not clearly on screen yet waits, hidden, and plays when scrolled to.
      if (el.getBoundingClientRect().top > window.innerHeight * 0.85) { el.style.opacity = '0'; io.observe(el) }
      else rise(el, Math.min(i++ * 70, 700))
    })
    tag()
    // Pages fill in after their data loads: animate those cards too, for the first moments only.
    const mo = new MutationObserver(tag)
    mo.observe(root, { childList: true, subtree: true })
    const stop = setTimeout(() => mo.disconnect(), 6000)

    let hot: HTMLElement | null = null
    const cool = () => { if (hot) { hot.classList.remove('fx-hot'); hot.style.transform = ''; hot = null } }
    const move = (e: PointerEvent) => {
      const el = (e.target as HTMLElement).closest<HTMLElement>('.glass, .glass-strong')
      if (el !== hot) cool()
      if (!el || !root.contains(el) || el.closest('[role="dialog"]')) return
      hot = el
      const r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height
      el.classList.add('fx-hot')
      el.style.setProperty('--mx', `${x * 100}%`); el.style.setProperty('--my', `${y * 100}%`)
      // Big panels only get the light; small cards tilt too.
      if (r.width < 720 && r.height < 520 && !el.style.animation) el.style.transform = `perspective(900px) rotateX(${(0.5 - y) * 5}deg) rotateY(${(x - 0.5) * 6}deg) translateY(-2px)`
    }
    root.addEventListener('pointermove', move, { passive: true })
    root.addEventListener('pointerleave', cool)
    return () => { mo.disconnect(); io.disconnect(); live.disconnect(); clearTimeout(stop); root.removeEventListener('pointermove', move); root.removeEventListener('pointerleave', cool); cool() }
  }, [k])
  return <div key={k} ref={ref} className="page-enter">{children}</div>
}
