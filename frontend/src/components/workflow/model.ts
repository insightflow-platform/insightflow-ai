// Data model for the workflow explorer: the real n8n structure (workflows.gen.json), node parameters
// (workflowParams.gen.json), the plain-language docs (workflowDocs.ts) and the replay engine that walks
// the real branches stage by stage. The replay never claims to be a live execution.
import gen from '../../data/workflows.gen.json'
import paramsGen from '../../data/workflowParams.gen.json'
import { WF_CATEGORY_LABEL, WF_DOCS, type Bi, type WfCategory, type WfDoc } from '../../data/workflowDocs'

export type Kind = 'trigger' | 'ai' | 'logic' | 'data' | 'action' | 'output'
export interface GNode { id: string; type: string; kind: Kind; x: number; y: number }
export interface GEdge { from: string; to: string; branch: number }
export interface GWorkflow { id: string; file: string; name: string; nodes: GNode[]; edges: GEdge[]; triggers: string[]; calls: string[] }
export interface NodeParams { out: string[]; p: Record<string, string | number | boolean> }
export type Role = 'main' | 'branch' | 'error' | 'fallback' | 'ai'
export interface REdge extends GEdge { key: string; role: Role; label: string }

export const GRAPHS = gen as GWorkflow[]
const PARAMS = paramsGen as unknown as Record<string, Record<string, NodeParams>>
export const DOCS = WF_DOCS
export const CATEGORY_ORDER: WfCategory[] = ['agents', 'monitoring', 'ml', 'decisions', 'operations']
export { WF_CATEGORY_LABEL }
export type { Bi, WfCategory, WfDoc }

export const docOf = (id: string) => DOCS.find((d) => d.id === id)
export const graphOf = (id: string) => GRAPHS.find((g) => g.id === id)
export const paramsOf = (id: string, node: string): NodeParams | undefined => PARAMS[id]?.[node]

/** A workflow with everything the explorer needs precomputed. */
export interface Model {
  id: string
  doc: WfDoc
  g: GWorkflow
  edges: REdge[]
  byId: Map<string, GNode>
  errNodes: Set<string>
  /** sub-node (model, tool, memory, parser) -> the agent or chain it plugs into */
  parentOf: Map<string, string>
  stageOf: Map<string, number>
  webhook?: { node: string; method: string; path: string }
}

const cache = new Map<string, Model>()
export function modelOf(id: string): Model | null {
  if (cache.has(id)) return cache.get(id)!
  const doc = docOf(id)
  const g = graphOf(id)
  if (!doc || !g) return null
  const byId = new Map(g.nodes.map((n) => [n.id, n]))
  const errStep = doc.steps.find((s) => s.nodes.includes('Prepare Error'))
  const errNodes = new Set(errStep?.nodes ?? [])
  const parentOf = new Map<string, string>()
  const edges: REdge[] = g.edges.map((e, i) => {
    if (e.branch < 0) {
      parentOf.set(e.from, e.to)
      return { ...e, key: `e${i}`, role: 'ai', label: '' }
    }
    const label = paramsOf(id, e.from)?.out[e.branch] ?? (e.branch === 0 ? 'main' : `out ${e.branch}`)
    const role: Role = label === 'error' ? (errNodes.has(e.to) ? 'error' : 'fallback') : label === 'main' ? 'main' : 'branch'
    return { ...e, key: `e${i}`, role, label }
  })
  const stageOf = new Map<string, number>()
  doc.steps.forEach((s, i) => s.nodes.forEach((n) => stageOf.set(n, i)))
  const wh = g.nodes.find((n) => n.type === 'webhook')
  const whp = wh ? paramsOf(id, wh.id)?.p : undefined
  const m: Model = {
    id, doc, g, edges, byId, errNodes, parentOf, stageOf,
    webhook: wh && whp ? { node: wh.id, method: String(whp.method ?? 'POST'), path: String(whp.path ?? '') } : undefined,
  }
  cache.set(id, m)
  return m
}

// ------------------------------------------------------------------ scenarios

export interface Scenario {
  key: string
  kind: 'main' | 'branch' | 'fallback' | 'error'
  /** node -> output label to follow */
  choice: Record<string, string>
  /** node whose error output is taken instead of its normal output */
  fail?: string
  node?: string
  label?: string
  target?: string
}

export interface Trace { order: string[]; used: Set<string>; decisions: Map<string, string> }

function defaultLabels(m: Model, n: GNode, trigger: string): string[] {
  const out = paramsOf(m.id, n.id)?.out ?? ['main']
  const has = (l: string) => m.edges.some((e) => e.from === n.id && e.label === l)
  if (n.type === 'if') {
    if (/webhook/i.test(n.id)) return [m.byId.get(trigger)?.type === 'webhook' ? 'true' : 'false']
    return ['true']
  }
  if (n.type === 'switch') return [out.find((l) => l !== 'error' && has(l)) ?? out[0]]
  if (n.type === 'splitInBatches') return ['loop', 'done']
  return ['main']
}

export function trace(m: Model, trigger: string, sc: Scenario): Trace {
  const order: string[] = []
  const used = new Set<string>()
  const decisions = new Map<string, string>()
  const seen = new Set<string>()
  const queue = [trigger]
  while (queue.length) {
    const id = queue.shift()!
    if (seen.has(id)) continue
    const n = m.byId.get(id)
    if (!n) continue
    seen.add(id)
    order.push(id)
    const follow = sc.fail === id ? ['error'] : sc.choice[id] ? [sc.choice[id]] : defaultLabels(m, n, trigger)
    if (n.type === 'if' || n.type === 'switch' || sc.fail === id) decisions.set(id, follow[0])
    for (const l of follow) {
      for (const e of m.edges) {
        if (e.from !== id || e.role === 'ai' || e.label !== l) continue
        used.add(e.key)
        queue.push(e.to)
      }
    }
  }
  // Sub-nodes (models, tools, memory, parsers) work when the node they plug into runs.
  const withSubs: string[] = []
  for (const id of order) {
    withSubs.push(id)
    for (const e of m.edges) {
      if (e.role === 'ai' && e.to === id) {
        used.add(e.key)
        if (!withSubs.includes(e.from)) withSubs.push(e.from)
      }
    }
  }
  return { order: withSubs, used, decisions }
}

export function scenariosFor(m: Model, trigger: string): Scenario[] {
  const main: Scenario = { key: 'main', kind: 'main', choice: {} }
  const base = trace(m, trigger, main)
  const onMain = new Set(base.order)
  const branches: Scenario[] = []
  for (const id of base.order) {
    const n = m.byId.get(id)!
    if ((n.type !== 'if' && n.type !== 'switch') || /webhook/i.test(id)) continue
    const taken = base.decisions.get(id)
    const alts = [...new Set(m.edges.filter((e) => e.from === id && e.role === 'branch' && e.label !== taken).map((e) => e.label))]
    for (const alt of alts) {
      const sc: Scenario = { key: `b:${id}:${alt}`, kind: 'branch', choice: { [id]: alt }, node: id, label: alt,
        target: m.edges.find((e) => e.from === id && e.label === alt)?.to }
      if (trace(m, trigger, sc).order.some((x) => !onMain.has(x))) { branches.push(sc); break }
    }
    if (branches.length >= 2) break
  }
  const fbEdge = m.edges.find((e) => e.role === 'fallback' && onMain.has(e.from) && m.byId.get(e.from)?.kind === 'ai')
  const fallback: Scenario | null = fbEdge ? { key: `f:${fbEdge.from}`, kind: 'fallback', choice: {}, fail: fbEdge.from, node: fbEdge.from, target: fbEdge.to } : null
  const errEdge = m.edges.find((e) => e.role === 'error' && onMain.has(e.from) && m.byId.get(e.from)?.kind !== 'trigger')
  const error: Scenario | null = errEdge ? { key: `x:${errEdge.from}`, kind: 'error', choice: {}, fail: errEdge.from, node: errEdge.from, target: errEdge.to } : null
  const out = [main]
  if (branches[0]) out.push(branches[0])
  if (fallback) out.push(fallback)
  if (error) out.push(error)
  if (branches[1] && out.length < 4) out.push(branches[1])
  return out
}

// ------------------------------------------------------------------ replay timeline

export interface Tick { stage: number; nodes: string[] }

/** Stage by stage, the nodes this path visits; sub-nodes light up together with the node they serve. */
export function ticksFor(m: Model, tr: Trace): Tick[] {
  const idx = new Map(tr.order.map((n, i) => [n, i]))
  const ticks: Tick[] = []
  m.doc.steps.forEach((s, si) => {
    const active = s.nodes.filter((n) => idx.has(n)).sort((a, b) => idx.get(a)! - idx.get(b)!)
    const groups = new Map<string, string[]>()
    const here = new Set(active)
    for (const n of active) {
      // A model can serve several agents (WF-08): group it with one that runs in this stage, if any.
      const parents = m.edges.filter((e) => e.role === 'ai' && e.from === n).map((e) => e.to)
      const key = parents.find((p) => here.has(p)) ?? (parents.length ? `sub:${parents[0]}` : n)
      groups.set(key, [...(groups.get(key) ?? []), n])
    }
    for (const nodes of groups.values()) ticks.push({ stage: si, nodes })
  })
  return ticks
}

// ------------------------------------------------------------------ presentation helpers

export const isSub = (m: Model, id: string) => m.parentOf.has(id)

export function nodeTypeLabel(type: string): string {
  const map: Record<string, string> = {
    webhook: 'Webhook', scheduleTrigger: 'Schedule', manualTrigger: 'Manual trigger', errorTrigger: 'Error trigger',
    executeWorkflowTrigger: 'Sub-workflow trigger', slackTrigger: 'Slack trigger', httpRequest: 'HTTP request',
    httpRequestTool: 'HTTP tool', code: 'Code', if: 'If', switch: 'Switch', merge: 'Merge', wait: 'Wait', set: 'Set',
    splitInBatches: 'Loop over items', splitOut: 'Split out', agent: 'AI agent', chainLlm: 'LLM chain',
    lmChatGroq: 'Groq model', lmChatGoogleGemini: 'Gemini model', memoryPostgresChat: 'Postgres memory',
    outputParserStructured: 'Output parser', gmail: 'Gmail', slack: 'Slack', executeWorkflow: 'Run workflow',
    respondToWebhook: 'Respond to webhook',
  }
  return map[type] ?? type
}

/** One short technical line for a node, used in the run log. */
export function nodeLine(m: Model, id: string): string {
  const p = paramsOf(m.id, id)?.p ?? {}
  if (p.method && p.path) return `${p.method} ${p.path}`
  if (p.cron) return `cron ${p.cron}`
  if (p.model) return String(p.model)
  if (p.calls) return String(p.calls)
  if (p.wait) return `wait ${p.wait}`
  if (p.resume) return `wait for ${p.resume}`
  if (p.field) return `split ${p.field}`
  return nodeTypeLabel(m.byId.get(id)?.type ?? '')
}

export const allCategories = (): { cat: WfCategory; docs: WfDoc[] }[] =>
  CATEGORY_ORDER.map((cat) => ({ cat, docs: DOCS.filter((d) => d.category === cat) }))

export const nodeCount = (id: string) => graphOf(id)?.nodes.length ?? 0
export const bi = (b: Bi, lang: 'en' | 'ar') => b[lang] || b.en

/** Six-column rows that always fill: 4 items as 2 x 2, 5 as 2 + 3, 3 as one row. Returns the span out of 6. */
export function spanOf(n: number, i: number): 2 | 3 | 6 {
  if (n === 1) return 6
  if (n === 4 || n === 2) return 3
  if (n === 5 && i < 2) return 3
  return 2
}
