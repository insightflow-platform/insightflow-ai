import { useEffect, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from 'react'
import { useTheme } from '../../context'
import { cn } from '../../lib/cn'
import { BRAND } from './brandIcons'

export const EASE = [0.16, 1, 0.3, 1] as const

/** Piecewise interpolation over keyframes with an ease-in-out between them (holds where values repeat). */
export function keyframes(p: number, times: number[], values: number[]): number {
  if (p <= times[0]) return values[0]
  const last = times.length - 1
  if (p >= times[last]) return values[last]
  let i = 0
  while (i < last && p > times[i + 1]) i++
  const span = times[i + 1] - times[i]
  const t = span <= 0 ? 1 : (p - times[i]) / span
  const e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2
  return values[i] + (values[i + 1] - values[i]) * e
}

/** Continuous camera path: monotone cubic through the keyframes, so speed never jumps and the camera never overshoots. */
export function glide(p: number, times: number[], values: number[]): number {
  const n = times.length - 1
  if (p <= times[0]) return values[0]
  if (p >= times[n]) return values[n]
  let i = 0
  while (i < n - 1 && p > times[i + 1]) i++
  const d = (k: number) => (values[k + 1] - values[k]) / Math.max(1e-6, times[k + 1] - times[k])
  const m = (k: number) => {
    if (k === 0 || k === n) return 0
    const a = d(k - 1), b = d(k)
    return a * b <= 0 ? 0 : (2 * a * b) / (a + b)
  }
  const h = times[i + 1] - times[i]
  const t = (p - times[i]) / h
  const t2 = t * t, t3 = t2 * t
  return (2 * t3 - 3 * t2 + 1) * values[i] + (t3 - 2 * t2 + t) * h * m(i) + (-2 * t3 + 3 * t2) * values[i + 1] + (t3 - t2) * h * m(i + 1)
}

/** 0 -> 1 -> 1 -> 0 window, linear ramps. */
export function windowed(p: number, a: number, b: number, c: number, d: number): number {
  if (p <= a || p >= d) return 0
  if (p < b) return (p - a) / (b - a)
  if (p <= c) return 1
  return 1 - (p - c) / (d - c)
}

export const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v)

export function useMedia(query: string, initial = false) {
  const [match, setMatch] = useState(() => (typeof window === 'undefined' ? initial : window.matchMedia(query).matches))
  useEffect(() => {
    const m = window.matchMedia(query)
    const f = () => setMatch(m.matches)
    f()
    m.addEventListener('change', f)
    return () => m.removeEventListener('change', f)
  }, [query])
  return match
}

/** Live viewport size (CSS px). Cameras are fitted to it so nothing clips at any size. */
export function useViewport() {
  const read = () => (typeof window === 'undefined' ? { w: 1440, h: 900 } : { w: window.innerWidth, h: window.innerHeight })
  const [vp, setVp] = useState(read)
  useEffect(() => {
    let raf = 0
    const f = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => setVp((o) => { const n = read(); return n.w === o.w && n.h === o.h ? o : n })) }
    window.addEventListener('resize', f)
    return () => { window.removeEventListener('resize', f); cancelAnimationFrame(raf) }
  }, [])
  return vp
}

/** Sequential caption window: fully out before the next comes in. Returns 0..1. */
export function captionWindow(p: number, a: number, b: number, fade = 0.028, last = false): number {
  return last ? windowed(p, a - fade, a, 1.01, 1.02) : windowed(p, a - fade, a, b, b + fade)
}

/** True while the element is near the viewport and the tab is visible. Used to pause rAF loops. */
export function useActive(ref: RefObject<Element>, margin = '120px') {
  const [active, setActive] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    let seen = false
    const update = () => setActive(seen && document.visibilityState === 'visible')
    const io = new IntersectionObserver(([e]) => { seen = e.isIntersecting; update() }, { rootMargin: margin })
    io.observe(el)
    document.addEventListener('visibilitychange', update)
    return () => { io.disconnect(); document.removeEventListener('visibilitychange', update) }
  }, [ref, margin])
  return active
}

/** Reads a CSS RGB-channel token (e.g. "--primary") as "r g b"; re-reads on theme change. */
export function useTokens(names: string[]) {
  const { theme } = useTheme()
  const [vals, setVals] = useState<Record<string, string>>({})
  const key = names.join(',')
  useEffect(() => {
    const cs = getComputedStyle(document.documentElement)
    const out: Record<string, string> = {}
    for (const n of key.split(',')) out[n] = cs.getPropertyValue(n).trim()
    setVals(out)
  }, [key, theme])
  return { vals, theme }
}

function isDarkHex(hex: string) {
  const n = parseInt(hex.slice(1), 16)
  const l = 0.2126 * ((n >> 16) & 255) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255)
  return l < 70
}

/** A real brand mark on a small glass tile. `glyph` replaces the logo for tools simple-icons lacks. */
export function BrandTile({ slug, glyph, size, className, style, title, light }: { slug?: keyof typeof BRAND | string; glyph?: ReactNode; size?: string; className?: string; style?: CSSProperties; title?: string; light?: boolean }) {
  const { theme } = useTheme()
  const b = slug ? BRAND[slug] : undefined
  // `light`: the tile has a literal white face in both themes, so the brand colour is always right.
  const fill = b ? (light ? (slug === 'react' ? '#087EA4' : b.hex) : theme === 'dark' && isDarkHex(b.hex) ? 'rgb(var(--fg))' : b.hex) : undefined
  return (
    <span
      className={cn('lp-tile grid shrink-0 place-items-center', className)}
      style={{ width: size, height: size, ...style }}
      title={title ?? b?.title}
    >
      {b ? (
        <svg viewBox="0 0 24 24" className="h-[52%] w-[52%]" aria-hidden><path d={b.path} fill={fill} /></svg>
      ) : (
        <span className="grid h-[52%] w-[52%] place-items-center text-fg [&>svg]:h-full [&>svg]:w-full" aria-hidden>{glyph}</span>
      )}
    </span>
  )
}

/** A figure in a caption: number in tabular Geist, label a step smaller. */
export function Figure({ value, label, tone = 'text-fg' }: { value: string; label: string; tone?: string }) {
  return (
    <div className="min-w-0">
      <div className={cn('num text-[26px] font-semibold leading-none tracking-[-0.03em] sm:text-[30px]', tone)}>{value}</div>
      <div className="mt-1.5 text-[13px] leading-snug text-muted">{label}</div>
    </div>
  )
}

export function useRafLoop(active: boolean, draw: (t: number, dt: number) => void) {
  const ref = useRef(draw)
  ref.current = draw
  useEffect(() => {
    if (!active) return
    let raf = 0
    let last = performance.now()
    const tick = (now: number) => {
      const dt = Math.min(64, now - last)
      last = now
      ref.current(now, dt)
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [active])
}

/** Spring that smooths scroll-scrubbed progress (wheel steps glide; reversible). */
export const SCRUB = { stiffness: 260, damping: 40, mass: 0.35, restDelta: 0.0001 } as const
