import { useEffect, useState, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { useI18n } from '../../context'
import { ROUTE_VARIANT, Signature } from './Signature'

// Accent per page, used for the hero's glow and the live chip.
const ACCENT: Record<string, string> = {
  '/app/risks': '--ok', '/app/health': '--ok', '/app/approvals': '--ok', '/app/incidents': '--crit', '/app/impact': '--warn',
  '/app/reports': '--warn', '/app/users': '--warn', '/app/predictive': '--purple', '/app/knowledge': '--purple', '/app/security': '--purple',
  '/app/analyst': '--cyan', '/app/data': '--cyan', '/app/customers': '--cyan',
}

function Clock() {
  const { lang } = useI18n()
  const [now, setNow] = useState(() => new Date())
  useEffect(() => { const id = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(id) }, [])
  return <span className="num tabular-nums" dir="ltr">{now.toLocaleTimeString(lang === 'ar' ? 'ar-EG' : 'en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</span>
}

export function PageHero({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  const { lang } = useI18n()
  const { pathname } = useLocation()
  const key = Object.keys(ROUTE_VARIANT).sort((a, b) => b.length - a.length).find((k) => (k === '/app' ? pathname === '/app' : pathname.startsWith(k))) ?? '/app'
  const accent = ACCENT[key] ?? '--primary'
  return (
    <div className="page-hero glass relative mb-7 overflow-hidden" style={{ ['--hero' as string]: `var(${accent})` }}>
      <div className="page-hero-glow" aria-hidden />
      <Signature variant={ROUTE_VARIANT[key] ?? 'orbit'} className="page-hero-canvas" />
      <div className="relative z-10 p-6 sm:px-8 sm:py-7">
        <div className="min-w-0 max-w-2xl">
          <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-line/70 bg-card/60 px-2.5 py-1 text-[11px] font-medium text-muted backdrop-blur">
            <span className="relative flex h-2 w-2"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[rgb(var(--hero))] opacity-60" /><span className="relative inline-flex h-2 w-2 rounded-full bg-[rgb(var(--hero))]" /></span>
            <span className="uppercase tracking-[0.12em]">{lang === 'ar' ? 'مباشر' : 'Live'}</span>
            <span className="text-line">|</span><Clock />
          </div>
          <h1 key={title} className="hero-title text-[30px] font-semibold leading-tight tracking-[-0.03em] text-fg sm:text-[38px]">
            {title.split(' ').map((w, i) => <span key={i} className="hero-word" style={{ animationDelay: `${i * 70}ms` }}>{w}{' '}</span>)}
          </h1>
          {subtitle && <p className="hero-sub mt-2 max-w-xl text-[15px] text-muted">{subtitle}</p>}
          {/* Filters sit under the title, on the quiet side, so they never cover the visual. */}
          {actions && <div className="hero-actions mt-5 flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      </div>
    </div>
  )
}
