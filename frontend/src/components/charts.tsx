import { useRef, type ReactNode } from 'react'
import { useRevealed } from './fx/reveal'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'

export const C = {
  blue: 'rgb(var(--primary))',
  purple: 'rgb(var(--purple))',
  cyan: 'rgb(var(--cyan))',
  green: 'rgb(var(--ok))',
  amber: 'rgb(var(--warn))',
  rose: 'rgb(var(--crit))',
  slate: 'rgb(var(--muted) / 0.55)',
  grid: 'rgb(var(--muted) / 0.16)',
  axis: 'rgb(var(--muted))',
}
export const PALETTE = [C.blue, C.cyan, C.purple, C.green, C.amber, C.rose, 'rgb(var(--blue-hi))', 'rgb(var(--cyan-hi))', 'rgb(var(--purple-hi))', C.slate]

export const axisProps = {
  stroke: C.axis,
  tick: { fill: C.axis, fontSize: 11, fontFamily: 'inherit' },
  tickLine: false,
  axisLine: false,
  tickMargin: 8,
} as const

interface TipPayload { name?: string | number; value?: number | string | number[]; color?: string; dataKey?: string | number; payload?: Record<string, unknown> }
interface TipProps {
  active?: boolean
  payload?: TipPayload[]
  label?: string | number
}

/** Dark glass tooltip; `format` renders each value, `labelFormat` the header. */
export function makeTooltip(format: (v: number, name: string) => string = (v) => String(v), labelFormat?: (l: string) => string) {
  return function ChartTooltip({ active, payload, label }: TipProps) {
    if (!active || !payload?.length) return null
    const head = label !== undefined && label !== '' ? String(label) : String(payload[0].payload?.name ?? '')
    return (
      <div className="glass-strong min-w-[9rem] rounded-xl px-3 py-2 text-xs" dir="ltr">
        {head && <div className="mb-1 font-medium text-fg">{labelFormat ? labelFormat(head) : head}</div>}
        {payload.map((p, i) => (
          <div key={i} className="flex items-center gap-2 text-muted">
            <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
            <span>{String(p.name ?? p.dataKey)}</span>
            <span className="num ms-auto ps-3 font-semibold text-fg">{typeof p.value === 'number' ? format(p.value, String(p.name)) : Array.isArray(p.value) ? p.value.map((x) => format(x, String(p.name))).join(' - ') : String(p.value)}</span>
          </div>
        ))}
      </div>
    )
  }
}

export const tip = (format?: (v: number, name: string) => string, labelFormat?: (l: string) => string) => (
  <Tooltip content={makeTooltip(format, labelFormat) as never} cursor={{ stroke: 'rgb(var(--fg) / 0.18)', strokeDasharray: '3 3', fill: 'rgb(var(--fg) / 0.04)' }} />
)

/** Mounts the chart when it scrolls into view so it draws in where it is seen, then keeps a light scan moving across it. */
function useInView<T extends Element>() {
  const ref = useRef<T>(null)
  return [ref, useRevealed(ref)] as const
}

export function ChartBox({ height = 260, children }: { height?: number; children: ReactNode }) {
  const [ref, seen] = useInView<HTMLDivElement>()
  return (
    <div ref={ref} style={{ height }} className="chart-live relative w-full" dir="ltr">
      {seen && (
        <div className="chart-reveal h-full w-full">
          <ResponsiveContainer width="100%" height="100%">
            {children as never}
          </ResponsiveContainer>
        </div>
      )}
      {seen && <div className="chart-scan" aria-hidden />}
    </div>
  )
}

/** Semi-circle gauge. `value` is 0..1. Colour follows the 0.55 / 0.78 churn thresholds unless `color` is set. */
export function Gauge({ value, label, sub, color, height = 150 }: { value: number; label: string; sub?: string; color?: string; height?: number }) {
  const v = Math.max(0, Math.min(1, value))
  const col = color ?? (v >= 0.78 ? C.rose : v >= 0.55 ? C.amber : C.green)
  const data = [{ name: 'v', value: v }, { name: 'rest', value: 1 - v }]
  const [ref, seen] = useInView<HTMLDivElement>()
  return (
    <div ref={ref} className="gauge-live relative mx-auto w-full max-w-[280px]" style={{ height, ['--gauge' as string]: col }} dir="ltr">
      {seen && <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={data} dataKey="value" startAngle={180} endAngle={0} cx="50%" cy="88%" innerRadius="95%" outerRadius="130%" stroke="none" cornerRadius={8} isAnimationActive animationDuration={1600} animationEasing="ease-out">
            <Cell fill={col} />
            <Cell fill="rgb(var(--fg) / 0.08)" />
          </Pie>
        </PieChart>
      </ResponsiveContainer>}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 text-center">
        <div className="num text-3xl font-semibold tracking-[-0.03em] text-fg">{label}</div>
        {sub && <div className="text-xs text-muted">{sub}</div>}
      </div>
    </div>
  )
}

export function LegendDots({ items }: { items: { label: string; color: string; value?: string }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full" style={{ background: i.color }} />
          {i.label}
          {i.value && <span className="num text-fg">{i.value}</span>}
        </li>
      ))}
    </ul>
  )
}

/** Horizontal importance bars (global SHAP etc.), drawn in plain HTML for crisp labels in both directions. */
export function BarList({ items, color = C.blue, format }: { items: { label: string; value: number; color?: string }[]; color?: string; format?: (v: number) => string }) {
  const max = Math.max(...items.map((i) => Math.abs(i.value)), 1e-9)
  return (
    <ul className="space-y-2">
      {items.map((i) => (
        <li key={i.label} className="grid grid-cols-[minmax(0,10rem)_1fr_auto] items-center gap-3 text-xs">
          <span className="truncate text-slate-300" title={i.label}>{i.label}</span>
          <div className="h-2 overflow-hidden rounded-full bg-surface/50">
            <div className="fx-bar h-full rounded-full" style={{ width: `${(Math.abs(i.value) / max) * 100}%`, background: i.color ?? color }} />
          </div>
          <span className="num w-14 text-end text-slate-300">{format ? format(i.value) : i.value.toFixed(3)}</span>
        </li>
      ))}
    </ul>
  )
}
