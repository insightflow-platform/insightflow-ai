import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, XAxis, YAxis } from 'recharts'
import type { ChartSpec } from '../types'
import { axisProps, C, ChartBox, PALETTE, tip } from './charts'
import { compact, num } from '../format'

const fmt = (v: number) => (Math.abs(v) >= 1000 ? num(v) : num(v, 2))

/** Renders the chart spec returned by the backend (`infer_chart`): line | bar | pie. */
export function ChatChart({ spec }: { spec: ChartSpec }) {
  const { type, x_key, series, data } = spec
  // A second series on a very different scale (orders next to revenue) gets its own right-hand axis.
  const peak = (k: string) => Math.max(1e-9, ...data.map((d) => Math.abs(Number((d as Record<string, unknown>)[k]) || 0)))
  const dual = series.length > 1 && (() => { const r = peak(series[0].key) / peak(series[1].key); return r > 20 || r < 0.05 })()
  const axisOf = (i: number) => (dual && i > 0 ? 'r' : 'l')
  const margin = { left: 0, right: dual ? 4 : 12, top: 8 }
  const legend = <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12, color: C.axis, paddingTop: 8 }} />
  const xTick = (v: string | number) => {
    const s = String(v)
    return s.length > 14 ? `${s.slice(0, 13)}…` : s
  }
  return (
    <div>
      {spec.title && <div className="mb-2 truncate text-xs text-muted">{spec.title}</div>}
      <ChartBox height={280}>
        {type === 'pie' ? (
          <PieChart>
            <Pie data={data} dataKey={series[0].key} nameKey={x_key} innerRadius="52%" outerRadius="85%" paddingAngle={2} stroke="none" label={false}>
              {data.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
            </Pie>
            {tip((v) => fmt(v))}
            {legend}
          </PieChart>
        ) : type === 'line' ? (
          <LineChart data={data} margin={margin}>
            <CartesianGrid stroke={C.grid} vertical={false} />
            <XAxis dataKey={x_key} {...axisProps} minTickGap={24} />
            <YAxis yAxisId="l" {...axisProps} tickFormatter={compact} width={52} />
            {dual && <YAxis yAxisId="r" orientation="right" {...axisProps} tickFormatter={compact} width={44} />}
            {tip((v) => fmt(v))}
            {series.length > 1 && legend}
            {series.map((s, i) => <Line key={s.key} yAxisId={axisOf(i)} type="monotone" dataKey={s.key} name={s.label} stroke={PALETTE[i]} strokeWidth={2.25} strokeDasharray={i > 0 ? '5 4' : undefined} dot={data.length <= 12 ? { r: 3, strokeWidth: 0, fill: PALETTE[i] } : false} activeDot={{ r: 4.5, strokeWidth: 2, stroke: 'rgb(var(--card))' }} />)}
          </LineChart>
        ) : (
          <BarChart data={data} margin={margin}>
            <CartesianGrid stroke={C.grid} vertical={false} />
            <XAxis dataKey={x_key} {...axisProps} tickFormatter={xTick} interval={0} angle={data.length > 6 ? -30 : 0} textAnchor={data.length > 6 ? 'end' : 'middle'} height={data.length > 6 ? 70 : 30} />
            <YAxis yAxisId="l" {...axisProps} tickFormatter={compact} width={52} />
            {dual && <YAxis yAxisId="r" orientation="right" {...axisProps} tickFormatter={compact} width={44} />}
            {tip((v) => fmt(v))}
            {series.length > 1 && legend}
            {series.map((s, i) => <Bar key={s.key} yAxisId={axisOf(i)} dataKey={s.key} name={s.label} fill={PALETTE[i]} radius={[6, 6, 0, 0]} maxBarSize={44} />)}
          </BarChart>
        )}
      </ChartBox>
    </div>
  )
}
