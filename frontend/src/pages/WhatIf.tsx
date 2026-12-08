import { useEffect, useMemo, useState } from 'react'
import { Area, CartesianGrid, ComposedChart, Line, XAxis, YAxis } from 'recharts'
import { Download, Printer } from 'lucide-react'
import { api, ApiError } from '../api'
import { Callout, download, ErrorBannerLite, SimBadge, SkeletonBlock, Stat, toCsv } from '../components/bits'
import { axisProps, C, ChartBox, LegendDots, tip } from '../components/charts'
import { Badge, Card, PageHeader, Select, Tabs as SegTabs } from '../components/legacy'
import { Button } from '../components/ui/button'
import { Slider } from '../components/ui/slider'
import { Switch } from '../components/ui/switch'
import { useI18n } from '../context'
import { compact, gbp, gbpCompact, num, pct, plainPct, shortDay } from '../format'

interface Pt { date: string; value: number }
interface Sim {
  simulated: boolean; simulation_note: string; target: 'revenue' | 'units'; unit: string; horizon_days: number; forecast_origin: string; forecast_model_version: string
  inputs: { demand_change_pct: number; discount_pct: number; elasticity: number | null; market_change_pct: Record<string, number> }
  baseline: { total: number; series: Pt[] }; scenario: { total: number; series: Pt[] }
  optimistic: { total: number; series: Pt[]; definition: string }; pessimistic: { total: number; series: Pt[]; definition: string }
  uncertainty_band: { level: number; lower_total: number; upper_total: number; source: string; daily: { date: string; lower: number; upper: number }[] }
  delta_vs_baseline: { absolute: number; pct: number }
  elasticity: { value: number; ci95: [number, number]; source: string; n: { observations: number; products: number }; note: string }
  estimated_profit: { estimated: boolean; baseline_margin_pct: number; scenario_profit_change_pct: number; note: string }
  assumptions: string[]; correlational_note: string
}
const MARKETS = ['United Kingdom', 'Europe', 'Rest of World']

export default function WhatIf() {
  const { t, td } = useI18n()
  const [target, setTarget] = useState<'revenue' | 'units'>('revenue')
  const [horizon, setHorizon] = useState('30')
  const [demand, setDemand] = useState(10)
  const [discount, setDiscount] = useState(5)
  const [userEl, setUserEl] = useState(false)
  const [el, setEl] = useState(-1)
  const [mk, setMk] = useState<Record<string, number>>({})
  const [cum, setCum] = useState(true)
  const [res, setRes] = useState<Sim | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(true)

  useEffect(() => {
    const ctl = new AbortController()
    const id = window.setTimeout(() => {
      setBusy(true)
      const market_change_pct = Object.fromEntries(Object.entries(mk).filter(([, v]) => v !== 0))
      api.post<Sim>('/whatif/simulate', { target, horizon_days: Number(horizon), demand_change_pct: demand, discount_pct: discount, elasticity: userEl ? el : undefined, market_change_pct }, undefined, { signal: ctl.signal })
        .then((r) => { setRes(r); setErr(null) })
        .catch((e) => { if ((e as Error).name !== 'AbortError') setErr(e instanceof ApiError ? e.message : 'SERVER') })
        .finally(() => { if (!ctl.signal.aborted) setBusy(false) })
    }, 450)
    return () => { window.clearTimeout(id); ctl.abort() }
  }, [target, horizon, demand, discount, userEl, el, mk])

  const money = target === 'revenue'
  const fmt = (v: number) => (money ? gbp(v) : num(v))
  const data = useMemo(() => {
    if (!res) return []
    let b = 0, s = 0, o = 0, p = 0, lo = 0, hi = 0
    return res.baseline.series.map((x, i) => {
      const bd = res.uncertainty_band.daily[i]
      const step = { b: x.value, s: res.scenario.series[i].value, o: res.optimistic.series[i].value, p: res.pessimistic.series[i].value, lo: bd.lower, hi: bd.upper }
      if (cum) { b += step.b; s += step.s; o += step.o; p += step.p; lo += step.lo; hi += step.hi; return { date: x.date, baseline: b, scenario: s, optimistic: o, pessimistic: p, band: [lo, hi] as [number, number] } }
      return { date: x.date, baseline: step.b, scenario: step.s, optimistic: step.o, pessimistic: step.p, band: [step.lo, step.hi] as [number, number] }
    })
  }, [res, cum])

  const csv = () => {
    if (!res) return
    const rows: (string | number)[][] = [['date', 'baseline', 'scenario', 'optimistic', 'pessimistic', 'band_lower_80', 'band_upper_80']]
    res.baseline.series.forEach((x, i) => rows.push([x.date, x.value, res.scenario.series[i].value, res.optimistic.series[i].value, res.pessimistic.series[i].value, res.uncertainty_band.daily[i].lower, res.uncertainty_band.daily[i].upper]))
    rows.push([], ['SIMULATED', res.simulation_note], ['inputs', JSON.stringify(res.inputs)], ['correlational_note', res.correlational_note], ...res.assumptions.map((a) => ['assumption', a]))
    download(`whatif_${target}_${res.horizon_days}d.csv`, toCsv(rows))
  }

  return (
    <>
      <PageHeader title={t('nav.whatif')} subtitle={t('wi.subtitle')} actions={<><Button variant="outline" onClick={csv} disabled={!res}><Download className="h-4 w-4" />{t('wi.csv')}</Button><Button variant="outline" onClick={() => window.print()} disabled={!res}><Printer className="h-4 w-4" />{t('wi.print')}</Button></>} />
      <div className="grid gap-4 xl:grid-cols-[320px_minmax(0,1fr)] print:block">
        <Card title={t('wi.inputs')} className="print:hidden">
          <div className="space-y-5">
            <div className="flex items-center justify-between gap-2"><SegTabs value={target} onChange={setTarget} items={[{ id: 'revenue', label: t('pred.revenue') }, { id: 'units', label: t('pred.units') }]} />
              <Select value={horizon} onChange={setHorizon} className="w-28">{[7, 14, 30, 42, 56].map((h) => <option key={h} value={h}>{t('pred.days', { n: h })}</option>)}</Select></div>
            <Ctl label={t('wi.demand')} value={`${demand > 0 ? '+' : ''}${demand}%`}><Slider value={demand} onValueChange={setDemand} min={-50} max={100} step={1} aria-label={t('wi.demand')} /></Ctl>
            <Ctl label={t('wi.discount')} value={`${discount}%`}><Slider value={discount} onValueChange={setDiscount} min={0} max={40} step={1} aria-label={t('wi.discount')} /></Ctl>
            <div>
              <div className="flex items-center justify-between"><span className="label !mb-0">{t('wi.ownElasticity')}</span><Switch checked={userEl} onCheckedChange={setUserEl} aria-label={t('wi.ownElasticity')} /></div>
              {userEl ? <Ctl label="" value={el.toFixed(1)}><Slider value={el} onValueChange={setEl} min={-6} max={0} step={0.1} aria-label={t('wi.elasticity')} /></Ctl> : <p className="mt-1 text-[11px] text-muted">{t('wi.pooled')}</p>}
            </div>
            <div className="space-y-3"><span className="label">{t('wi.markets')}</span>
              {MARKETS.map((m) => <Ctl key={m} label={td('mkt', m)} value={`${(mk[m] ?? 0) > 0 ? '+' : ''}${mk[m] ?? 0}%`}><Slider value={mk[m] ?? 0} onValueChange={(v) => setMk({ ...mk, [m]: v })} min={-50} max={50} aria-label={m} /></Ctl>)}</div>
            <Button variant="ghost" size="sm" onClick={() => { setDemand(0); setDiscount(0); setMk({}); setUserEl(false) }}>{t('wi.reset')}</Button>
          </div>
        </Card>

        <div className="space-y-4 print:space-y-3" id="whatif-report">
          {err && <ErrorBannerLite message={err} />}
          {!res && !err && <SkeletonBlock rows={3} h="h-40" />}
          {res && (
            <div className={busy ? 'opacity-60 transition-opacity' : 'transition-opacity'}>
              <div className="space-y-4">
                <div className="flex flex-wrap items-center gap-2"><SimBadge /><span className="text-xs text-slate-400">{res.simulation_note}</span></div>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  <Stat label={t('wi.baseline')} value={fmt(res.baseline.total)} sub={t('wi.model', { v: res.forecast_model_version })} />
                  <Stat label={t('wi.scenario')} value={fmt(res.scenario.total)} tone={res.delta_vs_baseline.absolute >= 0 ? 'ok' : 'bad'} sub={`${pct(res.delta_vs_baseline.pct)}, ${fmt(res.delta_vs_baseline.absolute)}`} />
                  <Stat label={t('wi.optimistic')} value={fmt(res.optimistic.total)} />
                  <Stat label={t('wi.pessimistic')} value={fmt(res.pessimistic.total)} />
                </div>
                <Card title={t('wi.chart')} subtitle={t('wi.band', { lo: fmt(res.uncertainty_band.lower_total), hi: fmt(res.uncertainty_band.upper_total) })}
                  action={<SegTabs value={cum ? 'c' : 'd'} onChange={(v) => setCum(v === 'c')} items={[{ id: 'c', label: t('wi.cumulative') }, { id: 'd', label: t('wi.daily') }]} />}>
                  <LegendDots items={[{ label: t('wi.baseline'), color: C.slate }, { label: t('wi.scenario'), color: C.blue }, { label: t('wi.optimistic'), color: C.green }, { label: t('wi.pessimistic'), color: C.rose }, { label: t('pred.band'), color: 'rgb(var(--purple) / 0.5)' }]} />
                  <ChartBox height={320}>
                    <ComposedChart data={data} margin={{ left: 0, right: 8, top: 12 }}>
                      <CartesianGrid stroke={C.grid} vertical={false} />
                      <XAxis dataKey="date" tickFormatter={shortDay} {...axisProps} minTickGap={24} />
                      <YAxis tickFormatter={money ? gbpCompact : compact} {...axisProps} width={56} />
                      {tip((v) => fmt(v), shortDay)}
                      <Area dataKey="band" name={t('pred.band')} stroke="none" fill={C.purple} fillOpacity={0.14} isAnimationActive={false} />
                      <Line dataKey="baseline" name={t('wi.baseline')} stroke={C.slate} strokeWidth={2} dot={false} isAnimationActive={false} />
                      <Line dataKey="optimistic" name={t('wi.optimistic')} stroke={C.green} strokeWidth={1.5} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
                      <Line dataKey="pessimistic" name={t('wi.pessimistic')} stroke={C.rose} strokeWidth={1.5} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
                      <Line dataKey="scenario" name={t('wi.scenario')} stroke={C.blue} strokeWidth={2.75} dot={false} isAnimationActive={false} />
                    </ComposedChart>
                  </ChartBox>
                  <p className="mt-2 text-[11px] text-muted">{t('wi.defs', { o: res.optimistic.definition, p: res.pessimistic.definition })}</p>
                </Card>
                <div className="grid gap-4 lg:grid-cols-2">
                  <Card title={t('wi.assumptions')}>
                    <ul className="list-disc space-y-1.5 ps-4 text-xs leading-relaxed text-slate-300">{res.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
                  </Card>
                  <Card title={t('wi.uncertainty')}>
                    <div className="space-y-2 text-xs text-slate-300">
                      <p>{res.uncertainty_band.source}</p>
                      <p><Badge tone="purple">{t('wi.elasticity')}</Badge> <span className="num">{res.elasticity.value.toFixed(2)}</span> (95% CI <span className="num">[{res.elasticity.ci95[0].toFixed(2)}, {res.elasticity.ci95[1].toFixed(2)}]</span>), {res.elasticity.source}</p>
                      <p className="text-muted">{res.elasticity.note}. n = <span className="num">{num(res.elasticity.n.observations)}</span> / <span className="num">{res.elasticity.n.products}</span></p>
                      {target === 'revenue' && <p><Badge tone="amber">{t('common.estimated')}</Badge> {t('wi.profit', { v: pct(res.estimated_profit.scenario_profit_change_pct), m: plainPct(res.estimated_profit.baseline_margin_pct) })} <span className="text-muted">{res.estimated_profit.note}</span></p>}
                    </div>
                  </Card>
                </div>
                <Callout tone="amber">{res.correlational_note}</Callout>
              </div>
            </div>
          )}
        </div>
      </div>
    </>
  )
}

const Ctl = ({ label, value, children }: { label: string; value: string; children: React.ReactNode }) => (
  <div>{label && <div className="mb-2 flex items-center justify-between text-xs"><span className="font-medium text-slate-300">{label}</span><span className="num font-semibold text-fg">{value}</span></div>}{!label && <div className="mb-1 text-end text-xs"><span className="num font-semibold text-fg">{value}</span></div>}{children}</div>
)
