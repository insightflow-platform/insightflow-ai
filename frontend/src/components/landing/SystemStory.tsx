import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { motion, useMotionTemplate, useMotionValue, useScroll, useSpring, useTransform, type MotionValue } from 'framer-motion'
import { MessageSquareText, Network, PlayCircle, ShieldCheck } from 'lucide-react'
import { useAuth, useI18n } from '../../context'
import type { Key } from '../../i18n'
import { CoreWorld, PARTS, WORLD_H, WORLD_W, type PartKey } from './CoreWorld'
import { BrandTile, captionWindow, Figure, glide, SCRUB, useViewport, windowed } from './shared'

// Scroll timeline (0..1 over the pinned section).
const STOPS: [number, number][] = [[0.2, 0.27], [0.34, 0.41], [0.48, 0.55], [0.62, 0.69], [0.76, 0.83]]
const FINAL: [number, number] = [0.92, 1]
// Order follows the orbit (152° -> 203° -> 278° -> 333° -> 30°), so the camera sweeps one way round instead of zigzagging.
const ORDER: PartKey[] = ['data', 'ai', 'gov', 'ml', 'auto']
// One camera point per stop (its middle): the camera keeps drifting through a stop instead of halting and lurching.
const TIMES = [0, 0.05, 0.16, STOPS[4][1], FINAL[0], FINAL[1]]
// Orbit turn (degrees) that brings each part to the front of the ring (90°): data 152°, ai 203°, gov 278°, ml 333°, auto 30°.
const ROT_T = [0, 0.1, ...STOPS.map(([a, b]) => (a + b) / 2), FINAL[0]]
const ROT_V = [0, 0, -62, -113, -188, -243, -300, -360]

type Cam = { s: number; x: number; y: number }
type Vp = { w: number; h: number }

/** World box size in px (the box is centred in the stage; the camera translates in % of it). */
const worldBox = (vp: Vp, desktop: boolean) => {
  const w = desktop ? Math.min(1180, vp.w * 0.92) : vp.w
  return { w, h: (w * WORLD_H) / WORLD_W }
}
// What has to stay in frame when the whole world shows: satellites with their names (fractions of the box from its centre).
const CONTENT = { x0: -0.46, x1: 0.46, y0: -0.34, y1: 0.36 }

/** Fit the whole world into a screen region (px, stage coordinates). */
function fitWorld(vp: Vp, box: { w: number; h: number }, r: { l: number; r: number; t: number; b: number }, max: number): Cam {
  const cw = (CONTENT.x1 - CONTENT.x0) * box.w
  const ch = (CONTENT.y1 - CONTENT.y0) * box.h
  const s = Math.max(0.45, Math.min(max, (r.r - r.l) / cw, (r.b - r.t) / ch))
  const ccx = (CONTENT.x0 + CONTENT.x1) / 2
  const ccy = (CONTENT.y0 + CONTENT.y1) / 2
  return { s, x: ((r.l + r.r) / 2 - vp.w / 2) / box.w - s * ccx, y: ((r.t + r.b) / 2 - vp.h / 2) / box.h - s * ccy }
}

function cameraFrames(vp: Vp, desktop: boolean, sign: number, copyBottom: number, finCap: number): Cam[] {
  const box = worldBox(vp, desktop)
  const pad = desktop ? 24 : 8
  // Hero: the world sits under the headline and fills what is left of the first screen.
  const hero = fitWorld(vp, box, { l: pad, r: vp.w - pad, t: copyBottom + (desktop ? 8 : 4), b: vp.h - (desktop ? 6 : 10) }, desktop ? 1.02 : 1.12)
  // Tour: the camera parks beside the captions and stays still; the planets orbit instead.
  const capW = Math.min(400, vp.w * 0.34) + 64
  const tour = desktop
    ? fitWorld(vp, box, sign > 0 ? { l: pad, r: vp.w - capW, t: 90, b: vp.h - 24 } : { l: capW, r: vp.w - pad, t: 90, b: vp.h - 24 }, 1.15)
    : fitWorld(vp, box, { l: pad, r: vp.w - pad, t: 76, b: vp.h * 0.56 }, 1.1)
  const fin = fitWorld(vp, box, { l: pad, r: vp.w - pad, t: desktop ? 92 : 76, b: desktop ? vp.h - 36 - finCap : vp.h * 0.6 }, desktop ? 1.05 : 1.1)
  return [hero, hero, tour, tour, fin, fin]
}

const FIGS: Record<PartKey | 'all', [string, Key][]> = {
  data: [['1,027,022', 'l4.op.data.f1'], ['5,939', 'l4.op.data.f2'], ['4,760', 'l4.op.data.f3']],
  ai: [['28/28', 'l4.op.ai.f1'], ['2', 'l4.op.ai.f2']],
  ml: [['21.6%', 'l4.op.ml.f1'], ['0.809', 'l4.op.ml.f2']],
  auto: [['20', 'l4.op.auto.f1'], ['£87,596.33', 'l4.op.auto.f2']],
  gov: [['4', 'l4.op.gov.f1'], ['0', 'l4.op.gov.f2']],
  all: [],
}

function HeroCopy({ center = false }: { center?: boolean }) {
  const { t } = useI18n()
  const { user } = useAuth()
  return (
    <div className={center ? 'mx-auto flex max-w-[920px] flex-col items-center text-center' : ''}>
      <h1 className={`text-balance font-semibold leading-[1.02] tracking-[-0.045em] text-fg ${center ? 'text-[clamp(40px,5.6vw,84px)]' : 'text-[clamp(36px,5vw,64px)]'}`}>
        {t('l4.hero.title')}
      </h1>
      <p className={`mt-5 max-w-[36rem] text-pretty text-[16px] leading-relaxed text-muted sm:text-[19px] ${center ? 'mx-auto' : ''}`}>{t('l4.hero.sub')}</p>
      <div className={`mt-7 flex flex-wrap items-center gap-3 ${center ? 'justify-center' : ''}`}>
        <Link to="/demo" className="btn-primary h-12 whitespace-nowrap px-6 text-[15px]"><PlayCircle className="h-[18px] w-[18px]" />{t('l4.demo')}</Link>
        <Link to={user ? '/app' : '/login'} className="btn-ghost h-12 whitespace-nowrap px-6 text-[15px]">{user ? t('l4.openApp') : t('l4.signin')}</Link>
      </div>
    </div>
  )
}

function Caption({ k, p }: { k: PartKey | 'all'; p: MotionValue<number> }) {
  const { t } = useI18n()
  const i = k === 'all' ? -1 : ORDER.indexOf(k)
  const [a, b] = i < 0 ? FINAL : STOPS[i]
  // Sequential: the previous caption has left before this one arrives, so two never overlap.
  const opacity = useTransform(p, (v) => captionWindow(v, a, b, 0.028, i < 0))
  const y = useTransform(p, (v) => (v < a ? 1 : -1) * (1 - captionWindow(v, a, b, 0.028, i < 0)) * 22)
  const vis = useTransform(opacity, (o) => (o < 0.01 ? 'hidden' : 'visible'))
  return (
    <motion.div style={{ opacity, y, visibility: vis }} className="glass-strong p-6 sm:p-7">
      <h3 className="text-balance text-[22px] font-semibold leading-tight tracking-[-0.025em] text-fg sm:text-[26px]">{t(`l4.op.${k}.t` as Key)}</h3>
      <p className={`mt-2.5 text-pretty text-[15px] leading-relaxed text-muted sm:text-[16px] ${k === 'all' ? 'mx-auto max-w-[34rem]' : ''}`}>{t(`l4.op.${k}.b` as Key)}</p>
      {FIGS[k].length > 0 && (
        <div className="mt-5 grid grid-cols-2 gap-x-5 gap-y-4 border-t border-line/70 pt-5">
          {FIGS[k].map(([v, l]) => <Figure key={l} value={v} label={t(l)} />)}
        </div>
      )}
    </motion.div>
  )
}

function Progress({ p }: { p: MotionValue<number> }) {
  const sx = useTransform(p, [0.13, 0.92], [0, 1], { clamp: true })
  const o = useTransform(p, [0.08, 0.14, 0.95, 1], [0, 1, 1, 0.4])
  return (
    <motion.div style={{ opacity: o }} className="absolute inset-x-0 bottom-0 h-[2px] overflow-hidden bg-line/50" aria-hidden>
      <motion.div style={{ scaleX: sx }} className="h-full origin-left bg-primary rtl:origin-right" />
    </motion.div>
  )
}

/** Hero + "everything in one place": one pinned stage, the camera scrubbed by scroll. */
export function SystemStory() {
  const { t, lang } = useI18n()
  const vp = useViewport()
  const desktop = vp.w >= 900
  const sign = lang === 'ar' ? -1 : 1
  const ref = useRef<HTMLElement>(null)
  const copyRef = useRef<HTMLDivElement>(null)
  const [copyBottom, setCopyBottom] = useState(desktop ? 420 : 400)
  useLayoutEffect(() => {
    const el = copyRef.current
    if (!el) return
    const f = () => setCopyBottom(el.offsetTop + el.offsetHeight)
    f()
    const ro = new ResizeObserver(f)
    ro.observe(el)
    return () => ro.disconnect()
  }, [lang])
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start start', 'end end'] })
  // A light spring on the scrub: wheel steps glide instead of jumping, and it still follows scroll both ways.
  const p = useSpring(scrollYProgress, SCRUB)

  // The camera depends on the viewport; `ver` re-runs the transforms when it changes without a scroll.
  const finRef = useRef<HTMLDivElement>(null)
  const [finCap, setFinCap] = useState(190)
  useLayoutEffect(() => {
    const el = finRef.current
    if (!el) return
    const f = () => setFinCap(el.offsetHeight || 190)
    f()
    const ro = new ResizeObserver(f)
    ro.observe(el)
    return () => ro.disconnect()
  }, [lang, desktop])
  const frames = useMemo(() => cameraFrames(vp, desktop, sign, copyBottom, finCap), [vp, desktop, sign, copyBottom, finCap])
  const framesRef = useRef(frames)
  framesRef.current = frames
  const ver = useMotionValue(0)
  useEffect(() => { ver.set(ver.get() + 1) }, [frames, ver])
  const cam = (pick: (c: Cam) => number) => ([v]: number[]) => glide(v, TIMES, framesRef.current.map(pick))
  const s = useTransform([p, ver], cam((f) => f.s))
  const rot = useTransform(p, (v) => glide(v, ROT_T, ROT_V))
  // The whole system sways on a slow loop while it turns, so the sun drifts too.
  const x = useTransform([p, ver, rot], ([v, , r]: number[]) => cam((f) => f.x * 100)([v]) + 3 * Math.sin((r * Math.PI) / 180))
  const y = useTransform([p, ver, rot], ([v, , r]: number[]) => cam((f) => f.y * 100)([v]) + 2 * Math.sin((2 * r * Math.PI) / 180))
  const stars = useTransform(rot, (r) => `${r * 1.6}px ${r * 0.35}px`)
  const starsB = useTransform(rot, (r) => `${r * 0.8}px ${r * 0.15}px`)
  const transform = useMotionTemplate`translate(${x}%, ${y}%) scale(${s})`

  const heroOut = useTransform(p, [0.012, 0.07], [0, 1], { clamp: true })
  const heroOpacity = useTransform(heroOut, (v) => 1 - v)
  const heroY = useTransform(heroOut, (v) => v * -56)
  const heroPE = useTransform(heroOut, (v) => (v > 0.5 ? 'none' : 'auto'))

  // Depth of field: while one part is in focus, the others and the core recede (fade only; per-frame blur was the main scroll cost).
  const focusOf = (v: number, skip: number) => {
    let d = 0
    STOPS.forEach(([a, b], j) => { if (j !== skip) d = Math.max(d, windowed(v, a - 0.06, a, b, b + 0.06)) })
    return d
  }
  const dims = {} as Record<PartKey, MotionValue<number>>
  ORDER.forEach((k, i) => {
    // eslint-disable-next-line react-hooks/rules-of-hooks
    dims[k] = useTransform(p, (v) => 1 - 0.55 * focusOf(v, i))
  })
  const coreOpacity = useTransform(p, (v) => 1 - 0.5 * focusOf(v, -1))

  const capPos = desktop
    ? 'absolute end-[max(5vw,calc((100vw-1240px)/2))] top-1/2 w-[min(400px,34vw)]'
    : 'absolute inset-x-4 bottom-[max(16px,env(safe-area-inset-bottom))]'

  return (
    <section id="system" ref={ref} className="relative h-[460vh]" aria-label={t('l4.nav.system')}>
      <div className="sticky top-0 h-[100svh] overflow-hidden">
        <motion.div ref={copyRef} style={{ opacity: heroOpacity, y: heroY, pointerEvents: heroPE }}
          className="absolute inset-x-5 top-[clamp(84px,12.5svh,132px)] z-20">
          <HeroCopy center />
        </motion.div>

        <div className="lp-space" aria-hidden>
          <div className="lp-nebula" />
          <motion.div className="lp-stars" style={{ backgroundPosition: stars }} />
          <motion.div className="lp-stars b" style={{ backgroundPosition: starsB }} />
        </div>
        <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2" style={{ width: worldBox(vp, desktop).w }}>
          <motion.div style={{ transform, willChange: 'transform' }} className="origin-center">
            <CoreWorld reduce={false} opacities={dims} coreOpacity={coreOpacity} rot={rot} />
          </motion.div>
        </div>

        <div className={capPos}>
          {ORDER.map((k) => (
            <div key={k} className={desktop ? 'absolute inset-x-0 top-0 -translate-y-1/2' : 'absolute inset-x-0 bottom-0'}><Caption k={k} p={p} /></div>
          ))}
        </div>
        <div ref={finRef} className={desktop ? 'absolute bottom-9 left-1/2 w-[min(680px,90vw)] -translate-x-1/2 text-center' : 'absolute inset-x-4 bottom-[max(16px,env(safe-area-inset-bottom))]'}>
          <Caption k="all" p={p} />
        </div>
        <Progress p={p} />
      </div>
    </section>
  )
}

/** Reduced-motion version: the same content, composed and still. */
export function SystemStatic() {
  const { t } = useI18n()
  const icon: Record<PartKey, JSX.Element> = {
    data: <BrandTile slug="postgresql" size="48px" />,
    ai: <BrandTile glyph={<MessageSquareText strokeWidth={1.6} />} size="48px" />,
    ml: <BrandTile glyph={<Network strokeWidth={1.6} />} size="48px" />,
    auto: <BrandTile slug="n8n" size="48px" />,
    gov: <BrandTile glyph={<ShieldCheck strokeWidth={1.6} />} size="48px" />,
  }
  return (
    <>
      <section className="mx-auto max-w-[1240px] px-5 pb-10 pt-28 lg:pt-36">
        <HeroCopy center />
        <div className="mx-auto mt-6 max-w-[1080px]"><CoreWorld reduce /></div>
      </section>
      <section id="system" className="mx-auto max-w-[1240px] scroll-mt-20 px-5 py-16">
        <h2 className="text-[clamp(30px,3.6vw,46px)] font-semibold leading-tight tracking-[-0.035em] text-fg">{t('l4.op.all.t')}</h2>
        <p className="mt-3 max-w-2xl text-[17px] leading-relaxed text-muted">{t('l4.op.all.b')}</p>
        <ul className="mt-10 divide-y divide-line/70 border-y border-line/70">
          {PARTS.map(({ k }) => (
            <li key={k} className="grid gap-5 py-8 sm:grid-cols-[48px_minmax(0,1fr)] lg:grid-cols-[48px_minmax(0,1.2fr)_minmax(0,1fr)] lg:gap-10">
              {icon[k]}
              <div className="min-w-0">
                <h3 className="text-balance text-[22px] font-semibold tracking-[-0.02em] text-fg">{t(`l4.op.${k}.t` as Key)}</h3>
                <p className="mt-1.5 max-w-[40rem] text-pretty text-[16px] leading-relaxed text-muted">{t(`l4.op.${k}.b` as Key)}</p>
              </div>
              <div className="flex flex-wrap gap-x-10 gap-y-4 sm:col-start-2 lg:col-start-3">{FIGS[k].map(([v, l]) => <Figure key={l} value={v} label={t(l)} />)}</div>
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}
