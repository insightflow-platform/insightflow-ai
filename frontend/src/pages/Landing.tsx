import { lazy, Suspense } from 'react'
import { Link } from 'react-router-dom'
import { useReducedMotion } from 'framer-motion'
import { PlayCircle } from 'lucide-react'
import { ErrorBoundary } from '../components/ErrorBoundary'
import { LogoMark } from '../components/Logo'
import { LandingNav } from '../components/landing/LandingNav'
import { SystemStatic, SystemStory } from '../components/landing/SystemStory'
import { useAuth, useI18n } from '../context'
import '../components/landing/landing.css'

// Below the fold: loaded after the hero so the first paint stays light.
const DataCity = lazy(() => import('../components/landing/DataCity'))
const N8nSection = lazy(() => import('../components/landing/N8nSection'))
const AskSection = lazy(() => import('../components/landing/AskSection'))

const Hold = ({ h }: { h: string }) => <div style={{ minHeight: h }} aria-hidden />

export default function Landing() {
  const { t } = useI18n()
  const { user } = useAuth()
  const reduce = useReducedMotion()
  return (
    <div className="lp-root min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:start-4 focus:top-4 focus:z-50 focus:rounded-full focus:bg-card focus:px-4 focus:py-2 focus:text-fg">{t('l4.skip')}</a>
      <LandingNav />
      <ErrorBoundary scope="page" name="landing">
        <main id="main">
          {reduce ? <SystemStatic /> : <SystemStory />}
          <section id="data" className="scroll-mt-0" aria-label={t('l4.nav.data')}>
            <Suspense fallback={<Hold h="100vh" />}><DataCity /></Suspense>
          </section>
          <Suspense fallback={<Hold h="100vh" />}><N8nSection /></Suspense>
          <Suspense fallback={<Hold h="60vh" />}><AskSection /></Suspense>

          <section className="mx-auto max-w-[1240px] px-5 pb-24 pt-10 sm:pb-32">
            <div className="glass-strong relative overflow-hidden px-6 py-16 text-center sm:px-12 sm:py-24">
              <div className="pointer-events-none absolute left-1/2 top-0 h-[340px] w-[340px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary/25 blur-[90px]" aria-hidden />
              <div className="relative">
                <div className="mx-auto mb-7 w-fit"><LogoMark size={52} /></div>
                <h2 className="mx-auto max-w-[18ch] text-balance text-[clamp(34px,4.6vw,64px)] font-semibold leading-[1.04] tracking-[-0.04em] text-fg">{t('l4.close.title')}</h2>
                <p className="mx-auto mt-4 max-w-[32rem] text-[17px] leading-relaxed text-muted">{t('l4.close.sub')}</p>
                <div className="mt-9 flex flex-wrap justify-center gap-3">
                  <Link to="/demo" className="btn-primary h-12 whitespace-nowrap px-6 text-[15px]"><PlayCircle className="h-[18px] w-[18px]" />{t('l4.demo')}</Link>
                  <Link to={user ? '/app' : '/login'} className="btn-ghost h-12 whitespace-nowrap px-6 text-[15px]">{user ? t('l4.openApp') : t('l4.signin')}</Link>
                </div>
              </div>
            </div>
          </section>
        </main>
        <footer className="border-t border-line/70">
          <div className="mx-auto flex max-w-[1240px] flex-col gap-2 px-5 py-8 text-[13px] text-muted sm:flex-row sm:items-center sm:justify-between">
            <span>{t('land.footer')}</span>
            <span>{t('l4.footer.depi')}</span>
          </div>
        </footer>
      </ErrorBoundary>
    </div>
  )
}
