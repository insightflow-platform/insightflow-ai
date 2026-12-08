import { useEffect, useMemo, useRef, useState } from 'react'
import { motion, useInView, useReducedMotion, useScroll, useTransform } from 'framer-motion'
import { cn } from '../../lib/cn'
import { modelOf, scenariosFor, ticksFor, trace, type Kind } from './model'
import './workflow.css'

const FILL: Record<Kind | 'error', string> = {
  trigger: 'fill-primary', ai: 'fill-purple', data: 'fill-cyan', logic: 'fill-muted', action: 'fill-ok', output: 'fill-warn', error: 'fill-crit',
}
const NW = 150
const NH = 64
const TICK_MS = 650

/** The real n8n layout in miniature. With `scrub`, it draws itself left to right as it scrolls into view.
 *  The shared error-handler cluster (the same in every workflow) is left out so the workflow's own shape reads.
 *  With `play`, it loops its main path stage by stage and reports the stage it is on. */
export function MiniGraph({ id, className, scrub = true, play = false, onStage }: {
  id: string; className?: string; scrub?: boolean; play?: boolean; onStage?: (stage: number) => void
}) {
  const m = modelOf(id)
  const ref = useRef<HTMLDivElement>(null)
  const reduce = useReducedMotion()
  const inView = useInView(ref, { amount: 0.4 })
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start 0.98', 'start 0.45'] })
  const clip = useTransform(scrollYProgress, [0, 1], ['inset(0% 100% 0% 0%)', 'inset(0% 0% 0% 0%)'])
  const nodes = useMemo(() => (m ? m.g.nodes.filter((n) => !m.errNodes.has(n.id)) : []), [m])
  const geo = useMemo(() => {
    if (!nodes.length) return null
    const xs = nodes.map((n) => n.x)
    const ys = nodes.map((n) => n.y)
    const minX = Math.min(...xs) - 20
    const minY = Math.min(...ys) - 20
    const w = Math.max(...xs) + NW + 20 - minX
    const h = Math.max(...ys) + NH + 20 - minY
    return { minX, minY, w, h }
  }, [nodes])

  // Looping replay of the main path (hero only).
  const ticks = useMemo(() => {
    if (!m || !play) return []
    const trig = m.g.triggers[0] ?? m.g.nodes[0].id
    return ticksFor(m, trace(m, trig, scenariosFor(m, trig)[0]))
  }, [m, play])
  const [pos, setPos] = useState(-1)
  useEffect(() => {
    if (!play || !ticks.length) return
    if (reduce) { setPos(ticks.length); return }
    if (!inView) return
    const t = window.setTimeout(() => setPos((p) => (p >= ticks.length ? -1 : p + 1)), pos >= ticks.length ? 2600 : TICK_MS)
    return () => window.clearTimeout(t)
  }, [play, ticks, pos, inView, reduce])
  const tickOf = useMemo(() => {
    const map = new Map<string, number>()
    ticks.forEach((t, i) => t.nodes.forEach((n) => map.set(n, i)))
    return map
  }, [ticks])
  const stage = pos >= 0 && pos < ticks.length ? ticks[pos].stage : pos >= ticks.length ? ticks[ticks.length - 1]?.stage ?? -1 : -1
  useEffect(() => { if (play && onStage) onStage(pos >= ticks.length ? -2 : stage) }, [play, onStage, stage, pos, ticks.length])
  const st = (nid: string): 'idle' | 'active' | 'done' => {
    if (!play || pos < 0) return 'idle'
    const k = tickOf.get(nid)
    if (k === undefined) return 'idle'
    return k < pos ? 'done' : k === pos ? 'active' : 'idle'
  }

  if (!m || !geo) return null
  const pos2 = (nid: string) => m.byId.get(nid)!
  const sub = (nid: string) => m.parentOf.has(nid)
  const shown = new Set(nodes.map((n) => n.id))
  return (
    <div ref={ref} className={cn('relative', className)} dir="ltr" aria-hidden>
      <motion.svg viewBox={`${geo.minX} ${geo.minY} ${geo.w} ${geo.h}`} preserveAspectRatio="xMidYMid meet" className="h-full w-full"
        style={scrub && !reduce ? { clipPath: clip } : undefined}>
        {m.edges.filter((e) => e.role !== 'error' && shown.has(e.from) && shown.has(e.to)).map((e) => {
          const a = pos2(e.from)
          const b = pos2(e.to)
          const lit = play && st(e.from) !== 'idle' && st(e.to) !== 'idle'
          if (e.role === 'ai') {
            const x1 = a.x + 36, y1 = a.y + 20, x2 = b.x + NW / 2, y2 = b.y + NH
            return <path key={e.key} d={`M${x1},${y1} C${x1},${(y1 + y2) / 2} ${x2},${(y1 + y2) / 2} ${x2},${y2}`} className={cn('wf-mini-edge ai', lit && 'lit')} />
          }
          const x1 = a.x + (sub(e.from) ? 36 : NW), y1 = a.y + NH / 2, x2 = b.x, y2 = b.y + NH / 2
          const dx = Math.max(40, Math.abs(x2 - x1) / 2)
          return <path key={e.key} d={`M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`} className={cn('wf-mini-edge', e.role === 'fallback' && 'fb', lit && 'lit')} />
        })}
        {nodes.map((n) => {
          const k = n.kind
          const s = st(n.id)
          return sub(n.id)
            ? <circle key={n.id} cx={n.x + 36} cy={n.y + 24} r={22} className={cn(FILL[k], 'wf-mini-sub', `is-${s}`)} />
            : (
              <g key={n.id} className={cn('wf-mini-node', `is-${s}`)}>
                <rect x={n.x} y={n.y} width={NW} height={NH} rx={16} className="wf-mini-box" strokeWidth={2} vectorEffect="non-scaling-stroke" />
                <rect x={n.x + 12} y={n.y + 14} width={36} height={36} rx={10} className={cn(FILL[k], 'opacity-80')} />
                <rect x={n.x + 58} y={n.y + 22} width={72} height={8} rx={4} className="fill-muted opacity-40" />
                <rect x={n.x + 58} y={n.y + 36} width={44} height={6} rx={3} className="fill-muted opacity-25" />
              </g>
            )
        })}
      </motion.svg>
    </div>
  )
}
