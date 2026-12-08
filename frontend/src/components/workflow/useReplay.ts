import { useCallback, useEffect, useMemo, useState } from 'react'
import { scenariosFor, ticksFor, trace, type Model, type Scenario } from './model'
import type { EdgeStatus, NodeStatus } from './WorkflowGraph'

export const SPEEDS = [0.5, 1, 2] as const
const BASE_MS = 1100

/** Replays the real structure tick by tick. pos = -1 before the run, ticks.length when finished. */
export function useReplay(m: Model) {
  const [trigger, setTriggerState] = useState(m.g.triggers[0] ?? m.g.nodes[0].id)
  const scenarios = useMemo(() => scenariosFor(m, trigger), [m, trigger])
  const [scKey, setScKey] = useState('main')
  const scenario: Scenario = scenarios.find((s) => s.key === scKey) ?? scenarios[0]
  const tr = useMemo(() => trace(m, trigger, scenario), [m, trigger, scenario])
  const ticks = useMemo(() => ticksFor(m, tr), [m, tr])
  const [pos, setPos] = useState(-1)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(1)

  useEffect(() => { setPos(-1); setPlaying(false) }, [tr])
  useEffect(() => {
    if (!playing) return
    if (pos >= ticks.length) { setPlaying(false); return }
    const timer = window.setTimeout(() => setPos((p) => p + 1), pos < 0 ? 250 : BASE_MS / speed)
    return () => window.clearTimeout(timer)
  }, [playing, pos, ticks.length, speed])

  const tickOf = useMemo(() => {
    const map = new Map<string, number>()
    ticks.forEach((t, i) => t.nodes.forEach((n) => map.set(n, i)))
    return map
  }, [ticks])
  const inTrace = useMemo(() => new Set(tr.order), [tr])
  const finished = pos >= ticks.length

  const nodeStatus = useCallback((id: string): NodeStatus => {
    if (pos < 0) return 'idle'
    if (!inTrace.has(id)) return 'off'
    if (finished) return 'done'
    const k = tickOf.get(id)
    if (k === undefined) return 'idle'
    return k < pos ? 'done' : k === pos ? 'active' : 'idle'
  }, [pos, inTrace, finished, tickOf])

  const edgeStatus = useCallback((key: string): EdgeStatus => {
    if (pos < 0) return 'idle'
    if (!tr.used.has(key)) return 'off'
    const e = m.edges.find((x) => x.key === key)!
    const s = nodeStatus(e.from)
    const t = nodeStatus(e.to)
    const reached = s === 'done' || s === 'active'
    if (reached && t === 'active') return 'flow'
    if (reached && t === 'done') return 'done'
    return 'idle'
  }, [pos, tr, m, nodeStatus])

  const play = () => {
    if (finished) setPos(-1)
    setPlaying(true)
  }
  const pause = () => setPlaying(false)
  const step = () => { setPlaying(false); setPos((p) => (p >= ticks.length ? 0 : p + 1)) }
  const reset = () => { setPlaying(false); setPos(-1) }
  const setTrigger = (t: string) => { setTriggerState(t); setScKey('main') }

  return {
    trigger, setTrigger, scenarios, scenario, setScenario: setScKey, tr, ticks, pos, playing, finished, speed, setSpeed,
    play, pause, step, reset, nodeStatus, edgeStatus,
    stage: pos >= 0 && pos < ticks.length ? ticks[pos].stage : -1,
    stagesOnPath: new Set(ticks.map((t) => t.stage)),
  }
}
export type Replay = ReturnType<typeof useReplay>
