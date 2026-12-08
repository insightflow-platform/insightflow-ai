import { useEffect, useRef, type ReactNode } from 'react'
import { motion, useMotionValue, useTransform, type MotionValue } from 'framer-motion'
import { Cpu, MessageSquareText, Network, ShieldCheck } from 'lucide-react'
import { useI18n } from '../../context'
import { BrandTile, useActive, useRafLoop, useTokens } from './shared'
import { BRAND } from './brandIcons'

// World coordinates: 1000 x 640 units. The core sits at (500, 330) on a tilted orbital plane.
export const WORLD_W = 1000
export const WORLD_H = 640
const CX = 500
const CY = 330
const RINGS = [
  { rx: 300, ry: 108 },
  { rx: 425, ry: 152 },
  { rx: 492, ry: 184 },
]
export type PartKey = 'data' | 'ai' | 'ml' | 'auto' | 'gov'
const onRing = (r: number, deg: number) => {
  const a = (deg * Math.PI) / 180
  return { x: CX + RINGS[r].rx * Math.cos(a), y: CY + RINGS[r].ry * Math.sin(a), depth: (Math.sin(a) + 1) / 2 }
}
export const PARTS: { k: PartKey; ring: number; deg: number }[] = [
  { k: 'data', ring: 0, deg: 152 },
  { k: 'ai', ring: 1, deg: 203 },
  { k: 'ml', ring: 0, deg: 333 },
  { k: 'auto', ring: 1, deg: 30 },
  { k: 'gov', ring: 1, deg: 278 },
]
export const PART_POS: Record<PartKey, { x: number; y: number; depth: number }> = Object.fromEntries(
  PARTS.map((p) => [p.k, onRing(p.ring, p.deg)]),
) as Record<PartKey, { x: number; y: number; depth: number }>

/** Where a part sits once the whole orbit has turned by `rot` degrees (scroll drives `rot`). */
export const orbitPos = (k: PartKey, rot: number) => {
  const p = PARTS.find((q) => q.k === k)!
  return onRing(p.ring, p.deg + rot)
}

const pct = (x: number, y: number) => ({ left: `${(x / WORLD_W) * 100}%`, top: `${(y / WORLD_H) * 100}%` })

function Chip({ children }: { children: ReactNode }) {
  return (
    <span className="lp-sub whitespace-nowrap rounded-full border border-line/80 bg-card/70 px-[0.7em] py-[0.25em] font-mono text-muted">{children}</span>
  )
}

/** A dark glossy planet with a rim of light; the icon sits on its face. */
function Planet({ k, size }: { k: PartKey; size: string }) {
  const slug = { data: 'postgresql', auto: 'n8n' }[k as 'data' | 'auto']
  const glyph = { ai: <MessageSquareText strokeWidth={1.7} />, ml: <Network strokeWidth={1.7} />, gov: <ShieldCheck strokeWidth={1.7} /> }[k as 'ai' | 'ml' | 'gov']
  return (
    <span className={`lp-planet lp-planet-${k}`} style={{ width: size, height: size }}>
      {slug
        ? <svg viewBox="0 0 24 24" className="lp-planet-icon" aria-hidden><path d={BRAND[slug].path} fill="#fff" /></svg>
        : <span className="lp-planet-icon [&>svg]:h-full [&>svg]:w-full" style={{ color: '#fff' }} aria-hidden>{glyph}</span>}
    </span>
  )
}

function Satellite({ k, opacity, rot }: { k: PartKey; opacity?: MotionValue<number>; rot?: MotionValue<number> }) {
  const { t } = useI18n()
  const still = useMotionValue(0)
  const r = rot ?? still
  const left = useTransform(r, (v) => `${(orbitPos(k, v).x / WORLD_W) * 100}%`)
  const top = useTransform(r, (v) => `${(orbitPos(k, v).y / WORLD_H) * 100}%`)
  // Nearer planets are larger and pass in front of the core; the one at the front shows its detail.
  // Front of the orbit = big and bright, back = small and faded: each part takes its turn up close.
  const scale = useTransform(r, (v) => (rot ? 0.5 + Math.pow(orbitPos(k, v).depth, 1.5) : 0.75 + 0.35 * orbitPos(k, v).depth))
  const fallbackO = useMotionValue(1)
  const o = useTransform([r, opacity ?? fallbackO] as MotionValue<number>[], ([v, base]: number[]) => base * (0.35 + 0.65 * orbitPos(k, v).depth))
  const zIndex = useTransform(r, (v) => (orbitPos(k, v).depth > 0.5 ? 10 : 4))
  const d = useTransform(r, (v) => (rot ? Math.min(1, Math.max(0, (orbitPos(k, v).depth - 0.88) / 0.1)) : 0))
  const vis = useTransform(d, (v) => (v < 0.02 ? 'hidden' : 'visible'))
  const tile = 'clamp(40px, 6.8cqw, 80px)'
  const small = 'clamp(18px, 3.1cqw, 38px)'
  // Governance sits above the core: its particles stream downwards, so its name goes above the tile, away from them.
  const above = false
  const label = { data: t('l4.core.data'), ai: t('l4.core.ai'), ml: t('l4.core.ml'), auto: t('l4.core.auto'), gov: t('l4.core.gov') }[k]
  const sub = { data: 'PostgreSQL', ai: 'Groq + Gemini', ml: 'XGBoost', auto: 'n8n', gov: `${t('l4.core.approvals')} + ${t('l4.core.audit')}` }[k]
  // Detail that only becomes legible when the camera zooms in.
  const extra = {
    data: <div className="flex gap-[0.6cqw]"><Chip>core</Chip><Chip>analytics</Chip><Chip>app</Chip></div>,
    ai: (
      <div className="flex flex-col items-start gap-[0.5cqw]">
        <span className="flex items-center gap-[0.6cqw]"><BrandTile glyph={<Cpu strokeWidth={1.6} />} size={small} title="Groq" /><span className="lp-sub text-muted">Groq</span></span>
        <span className="flex items-center gap-[0.6cqw]"><BrandTile slug="googlegemini" size={small} /><span className="lp-sub text-muted">Gemini ({t('l4.core.fallback')})</span></span>
      </div>
    ),
    ml: <div className="flex items-center gap-[0.7cqw]"><BrandTile slug="scikitlearn" size={small} /><BrandTile slug="python" size={small} /><Chip>SHAP</Chip></div>,
    auto: <div className="flex items-center gap-[0.7cqw]"><BrandTile slug="slack" size={small} /><Chip>20 workflows</Chip></div>,
    gov: <div className="flex gap-[0.6cqw]"><Chip>RBAC</Chip><Chip>app.audit_log</Chip></div>,
  }[k]
  const name = (
    <div className={above ? 'mb-[0.45em]' : 'mt-[0.45em]'}>
      <div className="lp-label lp-halo whitespace-nowrap font-semibold tracking-[-0.01em] text-fg">{label}</div>
      <div className="lp-sub lp-sat-sub lp-halo whitespace-nowrap text-muted">{sub}</div>
    </div>
  )
  return (
    <motion.div className="pointer-events-none absolute" style={{ left, top, opacity: o, zIndex }}>
      <motion.div className="relative flex flex-col items-center text-center"
        style={{ x: '-50%', y: `calc(${tile} / -2)`, scale, transformOrigin: `50% calc(${tile} / 2)` }}>
        {above && (
          <div className="absolute bottom-full left-1/2 flex w-max -translate-x-1/2 flex-col items-center">
            <motion.div className="mb-[0.9cqw]" style={{ opacity: d, visibility: vis }}>{extra}</motion.div>
            {name}
          </div>
        )}
        <Planet k={k} size={tile} />
        {!above && name}
        {!above && <motion.div className="absolute left-1/2 top-full mt-[0.9cqw] w-max -translate-x-1/2" style={{ opacity: d, visibility: vis }}>{extra}</motion.div>}
      </motion.div>
    </motion.div>
  )
}

/** Particles flowing from each part into the core, plus the 20 workflow moons around n8n. Paused off-screen. */
function Particles({ reduce, rot }: { reduce: boolean; rot?: MotionValue<number> }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const { vals, theme } = useTokens(['--primary', '--cyan', '--purple', '--fg'])
  const active = useActive(ref)
  const state = useRef<{ ps: { s: number; t: number; v: number; bend: number; r: number; c: number }[] } | null>(null)
  if (!state.current) {
    const ps = Array.from({ length: 64 }, (_, i) => ({
      s: i % 7, // 0-4: parts, 5-6: from the outer ring
      t: (i * 0.137) % 1,
      v: 0.05 + ((i * 37) % 11) / 220,
      bend: (((i * 53) % 17) - 8) / 8,
      r: 1.1 + ((i * 29) % 7) / 5,
      c: i % 3,
    }))
    state.current = { ps }
  }
  const size = useRef({ w: 0, h: 0, dpr: 1 })
  useEffect(() => {
    const c = ref.current
    if (!c) return
    const ro = new ResizeObserver(() => {
      const r = c.getBoundingClientRect()
      const dpr = Math.min(2, window.devicePixelRatio || 1)
      size.current = { w: c.offsetWidth || r.width, h: c.offsetHeight || r.height, dpr }
      c.width = Math.round(size.current.w * dpr)
      c.height = Math.round(size.current.h * dpr)
      if (reduce) draw(0, 0)
    })
    ro.observe(c)
    return () => ro.disconnect()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reduce])
  const keys: PartKey[] = ['data', 'ai', 'ml', 'auto', 'gov']
  const draw = (now: number, dt: number) => {
    const c = ref.current
    const ctx = c?.getContext('2d')
    if (!c || !ctx || !vals['--primary']) return
    const { w, h, dpr } = size.current
    const sx = (w / WORLD_W) * dpr
    const sy = (h / WORLD_H) * dpr
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, c.width, c.height)
    ctx.setTransform(sx, 0, 0, sy, 0, 0)
    const dark = theme === 'dark'
    ctx.globalCompositeOperation = dark ? 'lighter' : 'source-over'
    const cols = [vals['--primary'], vals['--cyan'], vals['--purple']].map((v) => v.split(' ').join(','))
    for (const p of state.current!.ps) {
      if (!reduce) p.t += (p.v * dt) / 1000
      if (p.t > 1) p.t -= 1
      let x0: number, y0: number
      if (p.s < 5) { const q = orbitPos(keys[p.s], rot?.get() ?? 0); x0 = q.x; y0 = q.y }
      else {
        const a = (p.bend * 3 + p.s) * 1.3
        x0 = CX + RINGS[2].rx * Math.cos(a); y0 = CY + RINGS[2].ry * Math.sin(a)
      }
      const tt = p.t * p.t * (3 - 2 * p.t)
      const mx = (x0 + CX) / 2 + p.bend * 40
      const my = (y0 + CY) / 2 - 30 + p.bend * 18
      const u = 1 - tt
      const x = u * u * x0 + 2 * u * tt * mx + tt * tt * CX
      const y = u * u * y0 + 2 * u * tt * my + tt * tt * CY
      const fade = Math.sin(Math.PI * Math.min(1, p.t * 1.15)) * (dark ? 0.9 : 0.7)
      ctx.beginPath()
      ctx.fillStyle = `rgba(${cols[p.c]},${fade.toFixed(3)})`
      ctx.arc(x, y, p.r * (1 - tt * 0.5), 0, Math.PI * 2)
      ctx.fill()
      if (dark) {
        ctx.fillStyle = `rgba(${cols[p.c]},${(fade * 0.18).toFixed(3)})`
        ctx.beginPath(); ctx.arc(x, y, p.r * 3.2, 0, Math.PI * 2); ctx.fill()
      }
    }
    // 20 workflows orbiting n8n (front half drawn larger).
    const a0 = orbitPos('auto', rot?.get() ?? 0)
    const spin = reduce ? 0.6 : now / 9000
    for (let i = 0; i < 20; i++) {
      const a = spin + (i / 20) * Math.PI * 2
      const depth = (Math.sin(a) + 1) / 2
      const x = a0.x + Math.cos(a) * 92
      const y = a0.y + Math.sin(a) * 30
      ctx.beginPath()
      ctx.fillStyle = `rgba(${cols[i % 2 ? 0 : 2]},${(0.35 + 0.6 * depth).toFixed(3)})`
      ctx.arc(x, y, 1.6 + 1.6 * depth, 0, Math.PI * 2)
      ctx.fill()
    }
    ctx.globalCompositeOperation = 'source-over'
  }
  useRafLoop(active && !reduce, draw)
  useEffect(() => { if (reduce || !active) draw(0, 0) })
  return <canvas ref={ref} className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden />
}

/** The core and its five parts. Purely presentational; the parent moves the camera. */
export function CoreWorld({ reduce, opacities, coreOpacity, rot }: {
  reduce: boolean
  opacities?: Partial<Record<PartKey, MotionValue<number>>>
  coreOpacity?: MotionValue<number>
  rot?: MotionValue<number>
}) {
  const { t } = useI18n()
  const core = 'clamp(150px, 27cqw, 300px)'
  return (
    <div className="lp-world relative aspect-[1000/640] w-full select-none" dir="ltr" role="img" aria-label={t('l4.core.aria')}>
      <svg viewBox={`0 0 ${WORLD_W} ${WORLD_H}`} className="absolute inset-0 h-full w-full overflow-visible" aria-hidden>
        <defs>
          <linearGradient id="lp-orbit" x1="0" x2="1" y1="0" y2="0">
            <stop offset="0" stopColor="rgb(var(--fg))" stopOpacity="0.04" />
            <stop offset="0.5" stopColor="rgb(var(--fg))" stopOpacity="0.2" />
            <stop offset="1" stopColor="rgb(var(--fg))" stopOpacity="0.04" />
          </linearGradient>
          <radialGradient id="lp-plane" cx="0.5" cy="0.5" r="0.5">
            <stop offset="0" stopColor="rgb(var(--primary))" stopOpacity="0.16" />
            <stop offset="0.55" stopColor="rgb(var(--cyan))" stopOpacity="0.05" />
            <stop offset="1" stopColor="rgb(var(--primary))" stopOpacity="0" />
          </radialGradient>
          <radialGradient id="lp-beam" gradientUnits="userSpaceOnUse" cx={CX} cy={CY} r={420}>
            <stop offset="0.1" stopColor="rgb(var(--cyan))" stopOpacity="0.6" />
            <stop offset="1" stopColor="rgb(var(--purple))" stopOpacity="0" />
          </radialGradient>
        </defs>
        <ellipse cx={CX} cy={CY} rx={RINGS[2].rx} ry={RINGS[2].ry} fill="url(#lp-plane)" />
        {RINGS.map((r, i) => (
          <g key={i}>
            <ellipse cx={CX} cy={CY} rx={r.rx} ry={r.ry} fill="none" stroke="url(#lp-orbit)" strokeWidth={i === 2 ? 0.8 : 1.1} strokeDasharray={i === 2 ? '2 6' : undefined} />
            {i < 2 && (
              <ellipse cx={CX} cy={CY} rx={r.rx} ry={r.ry} fill="none" stroke="rgb(var(--primary))" strokeOpacity="0.55" strokeWidth="1.4"
                strokeDasharray="36 400" strokeLinecap="round" className="lp-orbit-flow" style={{ animationDuration: `${9 + i * 5}s` }} />
            )}
          </g>
        ))}
      </svg>
      <Particles reduce={reduce} rot={rot} />
      <motion.div className="lp-core z-[5]" style={{ ...pct(CX, CY), width: core, height: core, x: '-50%', y: '-50%', opacity: coreOpacity }}>
        <div className="lp-core-halo" />
        <div className="lp-core-sphere">
          <div className="lp-core-aurora" />
          <div className="lp-core-sheen" />
        </div>
        {/* The brand mark (three rising nodes on one line) drawn as a lit constellation across the sphere. */}
        <svg viewBox="0 0 100 100" className="lp-core-mark absolute inset-0 h-full w-full" aria-hidden>
          <defs>
            <linearGradient id="lp-mark-line" x1="0" y1="1" x2="1" y2="0">
              <stop offset="0" stopColor="#fff" stopOpacity="0.55" />
              <stop offset="1" stopColor="#fff" stopOpacity="1" />
            </linearGradient>
          </defs>
          <path d="M29 63 L50 44 L71 32" fill="none" stroke="url(#lp-mark-line)" strokeWidth="2.6" strokeLinecap="round" />
          <circle cx="29" cy="63" r="4.4" fill="#fff" fillOpacity="0.75" />
          <circle cx="50" cy="44" r="4.6" fill="#fff" fillOpacity="0.88" />
          <circle cx="71" cy="32" r="5.6" fill="#fff" />
          <circle cx="71" cy="32" r="10" fill="none" stroke="#fff" strokeOpacity="0.35" strokeWidth="0.8" className="lp-mark-ping" />
        </svg>
        <div className="pointer-events-none absolute inset-x-0 bottom-[19%] text-center font-semibold" dir="ltr"
          style={{ color: 'rgb(255 255 255 / 0.92)', fontSize: 'clamp(9px, 1.3cqw, 16px)', letterSpacing: '-0.01em' }}>
          InsightFlow <span style={{ fontWeight: 500, opacity: 0.6 }}>AI</span>
        </div>
      </motion.div>
      {PARTS.map((p) => <Satellite key={p.k} k={p.k} opacity={opacities?.[p.k]} rot={rot} />)}
    </div>
  )
}
