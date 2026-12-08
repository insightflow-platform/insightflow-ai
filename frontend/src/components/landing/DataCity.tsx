import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { motion, useMotionTemplate, useMotionValue, useMotionValueEvent, useReducedMotion, useScroll, useSpring, useTransform, type MotionValue } from 'framer-motion'
import { useI18n } from '../../context'
import type { Key } from '../../i18n'
import REVENUE from '../../data/landingRevenue.json'
import { captionWindow, clamp01, Figure, glide, SCRUB, useViewport, windowed } from './shared'

// ---------------------------------------------------------------- isometric geometry
const U = 20
const C30 = 0.8660254
const iso = (x: number, y: number, z = 0): [number, number] => [(x - y) * C30 * U, (x + y) * 0.5 * U - z * U]
const pts = (a: [number, number][]) => a.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
function prism(x: number, y: number, w: number, d: number, z0: number, z1: number) {
  return {
    top: pts([iso(x, y, z1), iso(x + w, y, z1), iso(x + w, y + d, z1), iso(x, y + d, z1)]),
    left: pts([iso(x, y + d, z0), iso(x + w, y + d, z0), iso(x + w, y + d, z1), iso(x, y + d, z1)]),
    right: pts([iso(x + w, y, z0), iso(x + w, y + d, z0), iso(x + w, y + d, z1), iso(x + w, y, z1)]),
  }
}
const VB = { x: -370, y: -185, w: 880, h: 620 }

// ---------------------------------------------------------------- the real tables
type Schema = 'core' | 'analytics' | 'app'
interface Building { name: string; schema: Schema; x: number; y: number; w: number; d: number; h: number; label?: boolean; ml?: boolean }
const logH = (rows: number) => Math.max(1.2, 3.2 * Math.log10(rows) - 4)
const UNIFORM = 1.6
const TOWER = { x: 8, y: 8, w: 3, d: 3, h: logH(1_027_022) }
const APP_TABLES = [
  'action_executions', 'app_users', 'approval_requests', 'automation_runs', 'business_incidents', 'business_outcomes', 'circuit_breaker_states',
  'dead_letter_queue', 'decision_artifacts', 'decision_cache', 'doc_chunks', 'error_categories', 'error_events', 'eval_results',
  'incident_escalations', 'incident_events', 'ingest_batches', 'ingest_events', 'ingest_files', 'ingest_rows_quarantine', 'ingest_rows_staging',
  'model_drift', 'model_evaluations', 'model_failures', 'model_registry', 'model_versions', 'notification_failures', 'query_history',
  'recovery_actions', 'recovery_audit_logs', 'recovery_strategies', 'reports', 'retrain_jobs', 'retry_attempts', 'risk_register',
  'service_health', 'decisions', 'audit_log', 'forecasts', 'churn_scores', 'anomaly_alerts',
]
const ML = new Set(['forecasts', 'churn_scores', 'anomaly_alerts'])
const LABELLED = new Set(['forecasts', 'churn_scores', 'anomaly_alerts', 'decisions', 'audit_log'])
const BUILDINGS: Building[] = (() => {
  const out: Building[] = [
    { name: 'customers', schema: 'core', x: 15, y: 8.5, w: 2, d: 2, h: logH(5939), label: true },
    { name: 'customer_contacts', schema: 'core', x: 20, y: 8.5, w: 2, d: 2, h: logH(5939), label: true },
    { name: 'products', schema: 'core', x: 8.5, y: 15, w: 2, d: 2, h: logH(4760), label: true },
    { name: 'calendar_events', schema: 'core', x: 4.4, y: 15.4, w: 1.2, d: 1.2, h: logH(25) },
    { name: 'daily_kpis', schema: 'analytics', x: -2.6, y: 6.6, w: 2.2, d: 2.2, h: UNIFORM, label: true },
  ]
  // 41 app tables on a 7 x 6 grid; the labelled ones sit on the front row so they stay visible.
  // Labelled tables get spaced slots: ML outputs on the front row, decisions and audit_log on the back row.
  const SLOT: Record<string, number> = { forecasts: 36, churn_scores: 38, anomaly_alerts: 40, decisions: 2, audit_log: 5 }
  const free = Array.from({ length: 42 }, (_, i) => i).filter((i) => !Object.values(SLOT).includes(i))
  APP_TABLES.forEach((name, k) => {
    const i = SLOT[name] ?? free[k]
    const c = i % 7
    const r = Math.floor(i / 7)
    out.push({ name, schema: 'app', x: 12.6 + c * 1.35, y: -5.2 + r * 1.35, w: 0.95, d: 0.95, h: UNIFORM, label: LABELLED.has(name), ml: ML.has(name) })
  })
  return out
})()
const byName = (n: string) => BUILDINGS.find((b) => b.name === n)!
const center = (b: { x: number; y: number; w: number; d: number }) => [b.x + b.w / 2, b.y + b.d / 2] as const

const face = (c: string) => ({ top: `lp-t-${c}`, left: `lp-l-${c}`, right: `lp-r-${c}` })
const FACE: Record<Schema | 'locked' | 'tower', { top: string; left: string; right: string }> = {
  core: face('primary'), tower: face('primary'), analytics: face('cyan'), app: face('purple'), locked: face('muted'),
}

// ---------------------------------------------------------------- timeline (0..1 over the pinned section)
const T = { raw: [0.12, 0.24], rel: [0.31, 0.43], ana: [0.5, 0.61], grow: [0.69, 0.86], all: [0.93, 1] } as const
type Stop = keyof typeof T
const STOPS: Stop[] = ['raw', 'rel', 'ana', 'grow', 'all']
// The tower regrows early in its stop, so the stop rests on the finished tower and the real total.
const GROW_IN: [number, number] = [0.695, 0.8]
const TOTAL = REVENUE.reduce((a, m) => a + m.revenue, 0)
const MONTHS = REVENUE.length

/** Lit window rows on both visible faces: short dashes every floor, so towers read as buildings, not boxes. */
function windows(x: number, y: number, w: number, d: number, z0: number, z1: number) {
  const rows: string[] = []
  for (let z = z0 + 0.45; z < z1 - 0.25; z += 0.42) {
    rows.push(`M${iso(x + w * 0.14, y + d, z).join(',')}L${iso(x + w * 0.86, y + d, z).join(',')}`)
    rows.push(`M${iso(x + w, y + d * 0.14, z).join(',')}L${iso(x + w, y + d * 0.86, z).join(',')}`)
  }
  return rows.join('')
}

function Prism({ b, face, extraClass = '', lit }: { b: Pick<Building, 'x' | 'y' | 'w' | 'd'> & { z0?: number; z1: number }; face: typeof FACE.core; extraClass?: string; lit?: boolean }) {
  const g = prism(b.x, b.y, b.w, b.d, b.z0 ?? 0, b.z1)
  return (
    <g className={extraClass}>
      <polygon points={g.left} className={face.left} />
      <polygon points={g.right} className={face.right} />
      <polygon points={g.left} fill="url(#lp-shade)" />
      <polygon points={g.right} fill="url(#lp-shade)" />
      {lit && <path d={windows(b.x, b.y, b.w, b.d, b.z0 ?? 0, b.z1)} className="lp-win" strokeWidth="1.6" strokeDasharray="2.4 2.2" fill="none" />}
      <polygon points={g.top} className={face.top} />
      <polygon points={g.top} fill="none" className="stroke-fg/25" strokeWidth="0.6" strokeLinejoin="round" />
      <polyline points={pts([iso(b.x + b.w, b.y, b.z1), iso(b.x + b.w, b.y + b.d, b.z1), iso(b.x, b.y + b.d, b.z1)])} fill="none" className="stroke-fg/40" strokeWidth="0.8" />
    </g>
  )
}

/** One month of invoice_lines, stacked into the tower. Drops in during the growth stop. */
function Floor({ i, z0, z1, p }: { i: number; z0: number; z1: number; p: MotionValue<number> }) {
  const opacity = useTransform(p, (v) => {
    if (v < 0.645) return 1
    if (v < GROW_IN[0]) return Math.max(0, 1 - (v - 0.645) / 0.04)
    const g = (v - GROW_IN[0]) / (GROW_IN[1] - GROW_IN[0])
    return clamp01((g * MONTHS - i) * 1.4)
  })
  const y = useTransform(opacity, (o) => (1 - o) * -26)
  const nov = REVENUE[i].month.endsWith('-11')
  return (
    <motion.g style={{ opacity, y }}>
      <Prism b={{ ...TOWER, z0, z1 }} face={nov ? face('cyan') : FACE.tower} />
    </motion.g>
  )
}

function MlBuilding({ b, p }: { b: Building; p: MotionValue<number> }) {
  const g = useTransform(p, (v) => clamp01((v - 0.47) / 0.06))
  const left = useTransform(g, (k) => prism(b.x, b.y, b.w, b.d, 0, UNIFORM + k * 3.4).left)
  const right = useTransform(g, (k) => prism(b.x, b.y, b.w, b.d, 0, UNIFORM + k * 3.4).right)
  const top = useTransform(g, (k) => prism(b.x, b.y, b.w, b.d, 0, UNIFORM + k * 3.4).top)
  const glow = useTransform(p, (v) => windowed(v, 0.47, 0.52, 0.64, 0.69))
  return (
    <g>
      <motion.polygon points={left} className="lp-l-cyan" />
      <motion.polygon points={right} className="lp-r-cyan" />
      <motion.polygon points={top} className="lp-t-cyan" />
      <motion.polygon points={top} fill="none" className="stroke-cyan" strokeWidth="1.2" style={{ opacity: glow }} />
    </g>
  )
}

/** A table name on a small glass tag above its building (mono: it is an identifier). */
// Which name tags a stop shows: only the tables the stop is about, so tags never sit at a frame edge or under a caption.
const APP_TAGS = new Set(['decisions', 'audit_log', 'forecasts', 'churn_scores', 'anomaly_alerts'])
function tagOpacity(name: string, v: number) {
  if (name === 'invoice_lines') return 1
  if (APP_TAGS.has(name)) return Math.max(1 - clamp01((v - 0.05) / 0.035), windowed(v, 0.45, 0.49, 0.62, 0.655), clamp01((v - 0.885) / 0.04))
  return 1 - Math.max(windowed(v, 0.06, 0.1, 0.27, 0.305), windowed(v, 0.45, 0.49, 0.62, 0.655))
}

function Label({ b, p, z, ts = 1 }: { b: Building; p: MotionValue<number>; z?: number; ts?: number }) {
  const [cx, cy] = center(b)
  const lift = useTransform(p, (v) => (b.ml ? -clamp01((v - 0.47) / 0.06) * 3.4 * U : 0))
  const opacity = useTransform(p, (v) => tagOpacity(b.name, v))
  const [X, Y] = iso(cx, cy, z ?? b.h)
  // `ts` enlarges tags on a phone, where the whole city is drawn small.
  const w = (b.name.length * 5.75 + 12) * ts
  const h = 15 * ts
  return (
    <motion.g style={{ y: lift, opacity }} className="lp-tag">
      <rect x={X - w / 2} y={Y - 8 - h} width={w} height={h} rx={h / 2} className="lp-tag-bg" />
      <text x={X} y={Y - 8 - h * 0.31} textAnchor="middle" className="fill-fg font-mono font-medium" style={{ fontSize: 9.5 * ts }}>{b.name}</text>
    </motion.g>
  )
}

function Road({ from, to, p, locked }: { from: readonly [number, number]; to: readonly [number, number]; p: MotionValue<number>; locked?: boolean }) {
  const d = `M${iso(from[0], from[1]).join(',')} L${iso(to[0], to[1]).join(',')}`
  const lit = useTransform(p, (v) => clamp01((v - 0.27) / 0.07))
  const flow = useTransform(p, (v) => Math.max(windowed(v, 0.29, 0.33, 0.45, 0.5), 0.25 * clamp01((v - 0.45) / 0.05)))
  return (
    <g>
      <path d={d} className="stroke-line" strokeWidth="5" strokeLinecap="round" fill="none" />
      {locked
        ? <motion.path d={d} className="stroke-muted" strokeWidth="3" strokeLinecap="round" fill="none" strokeDasharray="3 5" style={{ opacity: lit }} />
        : <motion.path d={d} className="stroke-primary" strokeWidth="3" strokeLinecap="round" fill="none" style={{ pathLength: lit }} />}
      {!locked && <motion.path d={d} className="lp-flow stroke-cyan" strokeWidth="2.6" strokeLinecap="round" fill="none" strokeDasharray="1.5 10.5" style={{ opacity: flow }} />}
    </g>
  )
}

function SkyLink({ a, b, p, locked }: { a: [number, number]; b: [number, number]; p: MotionValue<number>; locked?: boolean }) {
  const d = `M${a[0]},${a[1]} Q${(a[0] + b[0]) / 2},${Math.min(a[1], b[1]) - 46} ${b[0]},${b[1]}`
  const lit = useTransform(p, (v) => clamp01((v - 0.27) / 0.07))
  const flow = useTransform(p, (v) => windowed(v, 0.29, 0.33, 0.45, 0.5))
  const base = useTransform(p, (v) => 0.35 + 0.65 * windowed(v, 0.26, 0.3, 0.46, 0.5))
  return (
    <motion.g style={{ opacity: base }}>
      {locked
        ? <motion.path d={d} fill="none" className="stroke-muted" strokeWidth="2.2" strokeLinecap="round" strokeDasharray="4 5" style={{ opacity: lit }} />
        : <motion.path d={d} fill="none" className="stroke-primary" strokeWidth="2.4" strokeLinecap="round" style={{ pathLength: lit }} />}
      {!locked && <motion.path d={d} fill="none" className="lp-flow stroke-cyan" strokeWidth="3" strokeLinecap="round" strokeDasharray="1.5 10.5" style={{ opacity: flow }} />}
      <circle cx={b[0]} cy={b[1]} r="3" className={locked ? 'fill-muted' : 'fill-primary'} />
    </motion.g>
  )
}

function Beam({ to, p, delay }: { to: Building; p: MotionValue<number>; delay: number }) {
  const [ax, ay] = iso(TOWER.x + 1.5, TOWER.y + 1.5, TOWER.h)
  const [cx, cy] = center(to)
  const [bx, by] = iso(cx, cy, UNIFORM + 3.4)
  const d = `M${ax},${ay} Q${(ax + bx) / 2},${Math.min(ay, by) - 70} ${bx},${by}`
  const len = useTransform(p, (v) => clamp01((v - 0.49 - delay) / 0.05))
  const o = useTransform(p, (v) => windowed(v, 0.48, 0.5, 0.63, 0.68))
  return <motion.path d={d} fill="none" className="stroke-cyan" strokeWidth="1.8" strokeLinecap="round" style={{ pathLength: len, opacity: o }} />
}

function Lock({ b }: { b: Building }) {
  const [cx, cy] = center(b)
  const [X, Y] = iso(cx, cy, b.h)
  return (
    <g transform={`translate(${X - 6},${Y - 30})`} className="text-fg">
      <rect x="0" y="5" width="12" height="9" rx="2" className="fill-card stroke-fg/70" strokeWidth="1.2" />
      <path d="M3 5V3.5a3 3 0 0 1 6 0V5" fill="none" className="stroke-fg/70" strokeWidth="1.2" />
    </g>
  )
}

function RowSlab({ p }: { p: MotionValue<number> }) {
  const k = useTransform(p, (v) => windowed(v, 0.06, 0.12, 0.24, 0.29))
  const x = useTransform(k, (v) => v * 2.4 * C30 * U)
  const y = useTransform(k, (v) => v * 2.4 * 0.5 * U)
  const g = prism(TOWER.x, TOWER.y, TOWER.w, TOWER.d, TOWER.h - 0.55, TOWER.h - 0.05)
  return (
    <motion.g style={{ x, y, opacity: k }}>
      <polygon points={g.left} className="lp-l-cyan" />
      <polygon points={g.right} className="lp-r-cyan" />
      <polygon points={g.top} className="lp-t-cyan stroke-cyan" strokeWidth="1" />
    </motion.g>
  )
}

/** The isometric city SVG. `p` drives every stop; pass a constant for the still version. */
function City({ p, still, ts = 1 }: { p: MotionValue<number>; still?: boolean; ts?: number }) {
  const { t } = useI18n()
  const floors = useMemo(() => {
    let z = 0
    return REVENUE.map((m) => {
      const h = (m.revenue / TOTAL) * TOWER.h
      const f = { z0: z, z1: z + h }
      z += h
      return f
    })
  }, [])
  const ghost = useTransform(p, (v) => windowed(v, 0.64, 0.69, 0.78, 0.81))
  const tower = prism(TOWER.x, TOWER.y, TOWER.w, TOWER.d, 0, TOWER.h)
  const sorted = [...BUILDINGS].sort((a, b) => a.x + a.w / 2 + a.y + a.d / 2 - (b.x + b.w / 2 + b.y + b.d / 2))
  const inv = center(TOWER)
  const cust = byName('customers')
  const prod = byName('products')
  const cont = byName('customer_contacts')
  const plate = (x0: number, y0: number, x1: number, y1: number) => pts([iso(x0, y0), iso(x1, y0), iso(x1, y1), iso(x0, y1)])
  const grid: string[] = []
  for (let i = -1; i <= 21; i += 1) grid.push(`M${iso(i, -3).join(',')}L${iso(i, 17).join(',')}`)
  for (let j = -3; j <= 17; j += 1) grid.push(`M${iso(-1, j).join(',')}L${iso(21, j).join(',')}`)
  const towerDepth = inv[0] + inv[1]
  const before = sorted.filter((b) => b.x + b.w / 2 + b.y + b.d / 2 <= towerDepth)
  const after = sorted.filter((b) => b.x + b.w / 2 + b.y + b.d / 2 > towerDepth)
  const renderB = (b: Building) =>
    b.ml ? <MlBuilding key={b.name} b={b} p={p} /> : <Prism key={b.name} b={{ ...b, z1: b.h }} lit={b.name !== 'customer_contacts'} face={b.name === 'customer_contacts' ? FACE.locked : FACE[b.schema]} />
  return (
    <svg viewBox={`${VB.x} ${VB.y} ${VB.w} ${VB.h}`} className="lp-city h-full w-full overflow-visible" role="img" aria-label={t('l4.city.aria')}>
      <defs>
        <linearGradient id="lp-shade" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fff" stopOpacity="0.12" />
          <stop offset="1" stopColor="#000" stopOpacity="0.22" />
        </linearGradient>
        <radialGradient id="lp-ground" cx="0.5" cy="0.5" r="0.5">
          <stop offset="0" stopColor="rgb(var(--primary))" stopOpacity="0.14" />
          <stop offset="1" stopColor="rgb(var(--primary))" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx={iso(10, 6)[0]} cy={iso(10, 6)[1]} rx="420" ry="230" fill="url(#lp-ground)" />
      <path d={grid.join('')} className="stroke-fg/[0.06]" strokeWidth="0.7" fill="none" />
      <polygon points={plate(3.6, 7.6, 12.2, 17.6)} className="fill-primary/[0.05] stroke-primary/20" strokeWidth="0.8" />
      <polygon points={plate(12.4, 7.6, 22.6, 11.2)} className="fill-primary/[0.05] stroke-primary/20" strokeWidth="0.8" />
      <polygon points={plate(12, -5.8, 22.4, 3.3)} className="fill-purple/[0.05] stroke-purple/20" strokeWidth="0.8" />
      <polygon points={plate(-3.3, 5.9, 0.3, 9.5)} className="fill-cyan/[0.05] stroke-cyan/20" strokeWidth="0.8" />
      {([['core', 12.2, 18.6], ['analytics', -1.5, 10.4], ['app', 22.4, -1.2]] as const).map(([n, x, y]) => {
        const [X, Y] = iso(x, y)
        return <text key={n} x={X} y={Y + 16} textAnchor="middle" className="fill-muted font-mono text-[11px] font-medium">{n}</text>
      })}
      <Road from={[TOWER.x + TOWER.w, inv[1]]} to={[cust.x, inv[1]]} p={p} />
      <Road from={[inv[0], TOWER.y + TOWER.d]} to={[inv[0] + 0, prod.y]} p={p} />
      <Road from={[cust.x + cust.w, center(cust)[1]]} to={[cont.x, center(cont)[1]]} p={p} locked />
      {before.map(renderB)}
      {/* invoice_lines: 25 monthly floors; a ghost outline holds its shape while it regrows. */}
      <motion.g style={{ opacity: ghost }}>
        <polygon points={tower.left} fill="none" className="stroke-primary/50" strokeDasharray="3 4" strokeWidth="0.9" />
        <polygon points={tower.right} fill="none" className="stroke-primary/50" strokeDasharray="3 4" strokeWidth="0.9" />
        <polygon points={tower.top} fill="none" className="stroke-primary/50" strokeDasharray="3 4" strokeWidth="0.9" />
      </motion.g>
      {floors.map((f, i) => <Floor key={i} i={i} z0={f.z0} z1={f.z1} p={p} />)}
      <RowSlab p={p} />
      {after.map(renderB)}
      <SkyLink a={iso(inv[0], inv[1], 9.4)} b={iso(...center(cust), cust.h)} p={p} />
      <SkyLink a={iso(inv[0], inv[1], 9.0)} b={iso(...center(prod), prod.h)} p={p} />
      <SkyLink a={iso(...center(cont), cont.h)} b={iso(...center(cust), cust.h)} p={p} locked />
      {!still && ['forecasts', 'churn_scores', 'anomaly_alerts'].map((n, i) => <Beam key={n} to={byName(n)} p={p} delay={i * 0.012} />)}
      <Lock b={cont} />
      {BUILDINGS.filter((b) => b.label).map((b) => <Label key={b.name} b={b} p={p} ts={ts} />)}
      <Label b={{ name: 'invoice_lines', schema: 'core', ...TOWER }} p={p} ts={ts} />
    </svg>
  )
}

// ---------------------------------------------------------------- captions
function RawRow() {
  const rows: [string, string][] = [
    ['invoice_no', '489434'], ['invoice_ts', '2009-12-01 07:45'], ['customer_id', '13085'], ['stock_code', '85048'],
    ['description', '15CM CHRISTMAS GLASS BALL 20 LIGHTS'], ['quantity', '12'], ['unit_price', '6.95'], ['line_amount', '83.40'],
  ]
  return (
    <dl dir="ltr" className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 rounded-xl border border-line/70 bg-bg/40 p-3.5 font-mono text-[12px] leading-relaxed">
      {rows.map(([k, v]) => (
        <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="truncate text-fg">{v}</dd></div>
      ))}
    </dl>
  )
}

function GrowCounter({ p }: { p: MotionValue<number> }) {
  const { t, lang } = useI18n()
  const [i, setI] = useState(0)
  useMotionValueEvent(p, 'change', (v) => {
    const g = clamp01((v - GROW_IN[0]) / (GROW_IN[1] - GROW_IN[0]))
    const n = Math.min(MONTHS - 1, Math.floor(g * MONTHS))
    if (n !== i) setI(n)
  })
  const m = REVENUE[i]
  const sofar = REVENUE.slice(0, i + 1).reduce((a, r) => a + r.revenue, 0)
  const max = Math.max(...REVENUE.map((r) => r.revenue))
  const monthName = new Date(`${m.month}-01T00:00:00`).toLocaleDateString(lang === 'ar' ? 'ar-EG' : 'en-GB', { month: 'long', year: 'numeric' })
  return (
    <div className="mt-5 border-t border-line/70 pt-5">
      <div className="text-[15px] font-medium text-fg">{monthName}</div>
      <div className="mt-3 grid grid-cols-2 gap-5">
        <Figure value={`£${(m.revenue / 1e6).toFixed(2)} m`} label={t('l4.city.grow.month')} />
        <Figure value={`£${(sofar / 1e6).toFixed(2)} m`} label={t('l4.city.grow.total')} tone="text-primary" />
      </div>
      <svg viewBox={`0 0 ${MONTHS * 8} 40`} className="mt-4 h-10 w-full" preserveAspectRatio="none" style={{ direction: 'ltr' }} aria-hidden>
        {REVENUE.map((r, j) => {
          const h = (r.revenue / max) * 38
          return <rect key={r.month} x={j * 8 + 1} y={40 - h} width="6" height={h} rx="1.5" className={j < i ? 'fill-primary/60' : j === i ? 'fill-cyan' : 'fill-line'} />
        })}
      </svg>
    </div>
  )
}

function Caption({ s, p }: { s: Stop; p: MotionValue<number> }) {
  const { t } = useI18n()
  const [a, b] = T[s]
  // Sequential: the previous caption has left before this one arrives.
  const opacity = useTransform(p, (v) => captionWindow(v, a, b, 0.028, s === 'all'))
  const y = useTransform(p, (v) => (v < a ? 1 : -1) * (1 - captionWindow(v, a, b, 0.028, s === 'all')) * 22)
  // visibility, not display: the phone camera measures each caption to frame the city above it.
  const vis = useTransform(opacity, (o) => (o < 0.01 ? 'hidden' : 'visible'))
  return (
    <motion.div style={{ opacity, y, visibility: vis }} className="glass-strong p-6 sm:p-7">
      <h3 className="text-balance text-[22px] font-semibold leading-tight tracking-[-0.025em] text-fg sm:text-[26px]">{t(`l4.city.${s}.t` as Key)}</h3>
      <p className="mt-2.5 text-pretty text-[15px] leading-relaxed text-muted sm:text-[16px]">{t(`l4.city.${s}.b` as Key)}</p>
      {s === 'raw' && <RawRow />}
      {s === 'rel' && (
        <div className="mt-4 flex flex-col gap-1.5 font-mono text-[12px] text-muted" dir="ltr">
          <span><span className="text-fg">invoice_lines</span> → customers</span>
          <span><span className="text-fg">invoice_lines</span> → products</span>
          <span><span className="text-fg">customer_contacts</span> → customers <span className="font-sans">({t('l4.city.locked')})</span></span>
        </div>
      )}
      {s === 'ana' && (
        <div className="mt-4 space-y-2.5">
          <div className="w-fit max-w-full rounded-2xl rounded-ss-md bg-primary px-3.5 py-2 text-[14px] text-on-primary">{t('l4.city.q')}</div>
          <pre dir="ltr" className="overflow-x-auto rounded-xl border border-line/70 bg-bg/40 p-3 font-mono text-[11.5px] leading-relaxed text-fg">{`SELECT p.description, SUM(l.line_amount)
FROM core.invoice_lines l
JOIN core.products p USING (stock_code)
WHERE l.invoice_date >= '2011-01-01'
GROUP BY 1 ORDER BY 2 DESC LIMIT 5;`}</pre>
          <p className="text-[12px] text-muted">{t('land.analystNote')}</p>
        </div>
      )}
      {s === 'grow' && <GrowCounter p={p} />}
      {s === 'all' && (
        <div className="mt-5 grid grid-cols-2 gap-x-5 gap-y-4 border-t border-line/70 pt-5">
          <Figure value="1,027,022" label={t('l4.op.data.f1')} />
          <Figure value="£19.64 m" label={t('l4.city.rev')} tone="text-primary" />
          <Figure value="5,939" label={t('l4.op.data.f2')} />
          <Figure value="4,760" label={t('l4.op.data.f3')} />
          <p className="col-span-2 text-[12px] leading-snug text-muted">{t('l4.city.note')}</p>
        </div>
      )}
    </motion.div>
  )
}

function StillCity() {
  const p = useMotionValue(1)
  return <City p={p} still />
}
function StillCaption({ s }: { s: Stop }) {
  const p = useMotionValue(T[s][0] + 0.01)
  return <Caption s={s} p={p} />
}

// ---------------------------------------------------------------- camera
// Each stop frames a box of the city (SVG units) inside the free part of the screen: beside the caption on a desktop,
// above it on a phone. Computed from the live viewport, so nothing is cut at any size or in RTL.
type Cam = { s: number; x: number; y: number }
type Box = [number, number, number, number]
const CITY: Box = [-238, -158, 492, 330]
const BOX: Record<'over' | Stop, Box> = {
  over: CITY,
  raw: [-150, -175, 190, 110],
  rel: [-165, -160, 252, 332],
  ana: [-80, -168, 482, 228],
  grow: [-210, -160, 262, 320],
  all: CITY,
}
const SMAX: Record<'over' | Stop, number> = { over: 1.15, raw: 1.7, rel: 1.5, ana: 1.5, grow: 1.5, all: 1.15 }
const VC = [VB.x + VB.w / 2, VB.y + VB.h / 2]
/** Base size of the city box in px (aspect of the viewBox); the camera scales from here. */
const cityBox = (vp: { w: number; h: number }, desktop: boolean) => {
  const w = desktop ? Math.min(vp.w, vp.h * 1.5) : vp.w
  return { w, h: (w * VB.h) / VB.w }
}

function frames(vp: { w: number; h: number }, desktop: boolean, sign: number, capH: Partial<Record<Stop, number>>): { times: number[]; cams: Cam[] } {
  const k = cityBox(vp, desktop).w / VB.w
  const m = Math.max(vp.w * 0.05, (vp.w - 1240) / 2)
  const capW = Math.min(400, vp.w * 0.34)
  const region = (st: 'over' | Stop) => {
    if (!desktop) {
      const ch = st === 'over' ? 0 : capH[st] ?? vp.h * 0.42
      return { l: 10, r: vp.w - 10, t: 76, b: vp.h - 16 - ch - 14 }
    }
    const side = st === 'over' ? 0 : capW + 48
    return sign > 0 ? { l: m + side, r: vp.w - 56, t: 100, b: vp.h - 32 } : { l: 56, r: vp.w - m - side, t: 100, b: vp.h - 32 }
  }
  const fit = (st: 'over' | Stop): Cam => {
    const [x0, y0, x1, y1] = BOX[st]
    const r = region(st)
    const s = Math.max(0.4, Math.min(SMAX[st], (r.r - r.l) / ((x1 - x0) * k), (r.b - r.t) / ((y1 - y0) * k)))
    return {
      s,
      x: (r.l + r.r) / 2 - vp.w / 2 - ((x0 + x1) / 2 - VC[0]) * k * s,
      y: (r.t + r.b) / 2 - vp.h / 2 - ((y0 + y1) / 2 - VC[1]) * k * s,
    }
  }
  const over = fit('over')
  return {
    times: [0, 0.04, (T.raw[0] + T.raw[1]) / 2, (T.rel[0] + T.rel[1]) / 2, (T.ana[0] + T.ana[1]) / 2, (T.grow[0] + T.grow[1]) / 2, T.all[0], T.all[1]],
    cams: [over, over, fit('raw'), fit('rel'), fit('ana'), fit('grow'), fit('all'), fit('all')],
  }
}

export default function DataCity() {
  const { t, lang } = useI18n()
  const reduce = useReducedMotion()
  const vp = useViewport()
  const desktop = vp.w >= 900
  const sign = lang === 'ar' ? -1 : 1
  const ref = useRef<HTMLDivElement>(null)
  const capRefs = useRef<Partial<Record<Stop, HTMLDivElement | null>>>({})
  const [capH, setCapH] = useState<Partial<Record<Stop, number>>>({})
  useLayoutEffect(() => {
    if (desktop || reduce) return
    const read = () => {
      const out: Partial<Record<Stop, number>> = {}
      STOPS.forEach((st) => { const el = capRefs.current[st]; if (el) out[st] = Math.round(el.offsetHeight) })
      setCapH((o) => (STOPS.every((st) => o[st] === out[st]) ? o : out))
    }
    read()
    const ro = new ResizeObserver(read)
    STOPS.forEach((st) => { const el = capRefs.current[st]; if (el) ro.observe(el) })
    return () => ro.disconnect()
  }, [desktop, reduce, lang])
  const { scrollYProgress: raw } = useScroll({ target: ref, offset: ['start start', 'end end'] })
  const scrollYProgress = useSpring(raw, SCRUB)
  const { times, cams } = useMemo(() => frames(vp, desktop, sign, capH), [vp, desktop, sign, capH])
  const camsRef = useRef(cams)
  camsRef.current = cams
  const ver = useMotionValue(0)
  useEffect(() => { ver.set(ver.get() + 1) }, [cams, ver])
  const cam = (pick: (c: Cam) => number) => ([v]: number[]) => glide(v, times, camsRef.current.map(pick))
  const s = useTransform([scrollYProgress, ver], cam((c) => c.s))
  const x = useTransform([scrollYProgress, ver], cam((c) => c.x))
  const y = useTransform([scrollYProgress, ver], cam((c) => c.y))
  const transform = useMotionTemplate`translate(${x}px, ${y}px) scale(${s})`
  const box = cityBox(vp, desktop)

  const head = (
    <div className="mx-auto max-w-[1240px] px-5 pt-28 sm:pt-40">
      <h2 className="max-w-[16ch] text-balance text-[clamp(34px,4.6vw,64px)] font-semibold leading-[1.04] tracking-[-0.04em] text-fg">{t('l4.city.title')}</h2>
      <p className="mt-4 max-w-[36rem] text-[17px] leading-relaxed text-muted">{t('l4.city.sub')}</p>
    </div>
  )

  if (reduce) {
    return (
      <>
        {head}
        <div className="mx-auto max-w-[1240px] px-5 py-12">
          <div className="mx-auto aspect-[780/590] w-full max-w-[900px]"><StillCity /></div>
          <div className="mx-auto mt-8 grid max-w-[900px] gap-4 md:grid-cols-2">
            {STOPS.filter((st) => st !== 'grow').map((st) => <StillCaption key={st} s={st} />)}
          </div>
        </div>
      </>
    )
  }

  return (
    <>
      {head}
      <div ref={ref} data-story="city" className="relative h-[420vh]">
        <div className="sticky top-0 h-[100svh] overflow-hidden">
          <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2" style={{ width: box.w, height: box.h }}>
            <motion.div style={{ transform }} className="h-full w-full origin-center"><City p={scrollYProgress} ts={desktop ? 1 : 1.7} /></motion.div>
          </div>
          <div className={desktop
            ? 'absolute start-[max(5vw,calc((100vw-1240px)/2))] top-1/2 w-[min(400px,34vw)]'
            : 'absolute inset-x-4 bottom-[max(16px,env(safe-area-inset-bottom))]'}>
            {STOPS.map((st) => (
              <div key={st} ref={(el) => { capRefs.current[st] = el }} className={desktop ? 'absolute inset-x-0 top-0 -translate-y-1/2' : 'absolute inset-x-0 bottom-0'}><Caption s={st} p={scrollYProgress} /></div>
            ))}
          </div>
        </div>
      </div>
    </>
  )
}

