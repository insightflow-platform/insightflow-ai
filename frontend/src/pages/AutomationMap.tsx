import { memo, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import '../components/workflow/workflow.css'
import { bi, docOf } from '../components/workflow/model'
import { useI18n } from '../context'
import { cn } from '../lib/cn'
import type { Workflow } from '../types'

const COL_W = 236
const ROW_H = 92

function layout(ws: Workflow[]) {
  const ids = new Set(ws.map((w) => w.id))
  const deps = new Map(ws.map((w) => [w.id, (w.dependencies ?? []).filter((d) => ids.has(d))]))
  const depth = new Map<string, number>()
  const level = (id: string, stack: string[] = []): number => {
    if (depth.has(id)) return depth.get(id)!
    if (stack.includes(id)) return 0
    const d = deps.get(id) ?? []
    const v = d.length ? 1 + Math.max(...d.map((x) => level(x, [...stack, id]))) : 0
    depth.set(id, v)
    return v
  }
  ws.forEach((w) => level(w.id))
  const PER = 6
  const pos = new Map<string, { x: number; y: number }>()
  const byDepth = new Map<number, string[]>()
  ws.forEach((w) => { const d = depth.get(w.id) ?? 0; byDepth.set(d, [...(byDepth.get(d) ?? []), w.id]) })
  let y = 0
  Array.from(byDepth.keys()).sort((a, b) => a - b).forEach((d) => {
    const list = byDepth.get(d)!
    list.forEach((id, i) => pos.set(id, { x: (i % PER) * COL_W, y: y + Math.floor(i / PER) * ROW_H }))
    y += Math.ceil(list.length / PER) * ROW_H + 48
  })
  return { pos, deps, height: y }
}

type MapData = { id: string; title: string; runs: number; errors: number; rate: number | null; runsLabel: string }
type MapNode = Node<MapData, 'wfmap'>

const MapNodeView = memo(function MapNodeView({ data }: NodeProps<MapNode>) {
  const tone = data.runs === 0 ? 'text-muted' : data.rate !== null && data.rate < 80 ? 'text-crit' : data.errors > 0 ? 'text-warn' : 'text-ok'
  return (
    <div className="wf-node w-[200px] rounded-2xl border px-3 py-2.5 text-start" dir="ltr">
      <Handle type="target" position={Position.Left} className="wf-handle" />
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-mono text-[11px] text-muted">{data.id}</span>
        <span className={cn('num text-[11px] font-semibold', tone)}>{data.runsLabel}</span>
      </div>
      <div className="mt-0.5 truncate text-[13px] font-semibold tracking-[-0.01em] text-fg" title={data.title}>{data.title}</div>
      <Handle type="source" position={Position.Right} className="wf-handle" />
    </div>
  )
})
const nodeTypes = { wfmap: MapNodeView }

export default function AutomationMap({ workflows }: { workflows: Workflow[] }) {
  const { t, lang } = useI18n()
  const navigate = useNavigate()
  const { nodes, edges, height } = useMemo(() => {
    const { pos, deps, height } = layout(workflows)
    const nodes: MapNode[] = workflows.map((w) => {
      const doc = docOf(w.id)
      return {
        id: w.id, type: 'wfmap', position: pos.get(w.id)!, draggable: false,
        data: { id: w.id, title: doc ? bi(doc.title, lang) : w.name.replace(/^WF-\d+\s*/, ''), runs: w.runs, errors: w.errors, rate: w.success_rate,
          runsLabel: w.runs === 0 ? t('auto.never') : `${w.runs} ${t('auto.runs').toLowerCase()}` },
        ariaLabel: `${w.id} ${doc ? bi(doc.title, lang) : w.name}`,
      }
    })
    const edges: Edge[] = workflows.flatMap((w) => (deps.get(w.id) ?? []).map((d) => ({
      id: `${d}->${w.id}`, source: d, target: w.id, className: 'wf-map-edge',
      style: { stroke: 'rgb(var(--primary) / 0.55)', strokeWidth: 1.6 },
      markerEnd: { type: MarkerType.ArrowClosed, color: 'rgb(var(--primary))', width: 16, height: 16 },
    })))
    return { nodes, edges, height: Math.min(640, Math.max(300, height + 40)) }
  }, [workflows, lang, t])
  return (
    <div style={{ height }} className="wf-canvas w-full" dir="ltr">
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 28 }}
        nodesConnectable={false} nodesDraggable={false} elementsSelectable={false} zoomOnScroll={false} preventScrolling={false}
        onNodeClick={(_, n) => navigate(`/app/automation/${n.id}`)} proOptions={{ hideAttribution: true }} minZoom={0.2} aria-label={t('auto.map')}>
        <Background gap={22} size={1.2} /><Controls showInteractive={false} position="bottom-left" />
      </ReactFlow>
    </div>
  )
}
