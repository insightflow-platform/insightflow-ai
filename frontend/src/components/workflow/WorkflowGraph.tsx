import { memo, useEffect, useMemo, useRef } from 'react'
import {
  Background, BaseEdge, type ReactFlowInstance, Controls, EdgeLabelRenderer, getBezierPath, getSmoothStepPath, Handle, Position, ReactFlow,
  type Edge, type EdgeProps, type Node, type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useReducedMotion } from 'framer-motion'
import { Check } from 'lucide-react'
import { useI18n } from '../../context'
import { cn } from '../../lib/cn'
import { iconFor, KIND_TONE } from './icons'
import { isSub, nodeTypeLabel, type Kind, type Model, type Role } from './model'
import './workflow.css'

// React Flow 13 reads a numeric padding as pixels. Leave room for the zoom controls (left) and legend (top).
const FIT = { padding: { top: 64, right: 28, bottom: 28, left: 64 }, maxZoom: 1.1 }

export type NodeStatus = 'idle' | 'active' | 'done' | 'off'
export type EdgeStatus = 'idle' | 'flow' | 'done' | 'off'

type WfNodeData = { name: string; type: string; kind: Kind; err: boolean; status: NodeStatus; selected: boolean; outs: number; hasSubs: boolean }
type WfEdgeData = { role: Role; label: string; status: EdgeStatus; back: boolean }
type WfNode = Node<WfNodeData, 'wf' | 'sub'>
type WfEdge = Edge<WfEdgeData, 'wf'>

const W = 184
const tone = (d: WfNodeData) => KIND_TONE[d.err ? 'error' : d.kind]

const MainNode = memo(function MainNode({ data }: NodeProps<WfNode>) {
  const Icon = iconFor(data.type)
  const t = tone(data)
  const h = Math.max(62, data.outs * 15 + 10)
  return (
    <div style={{ width: W, minHeight: h }}
      className={cn('wf-node group relative flex items-center gap-2.5 rounded-2xl border px-2.5 py-2', `is-${data.status}`, data.selected && 'is-selected', data.err && 'is-err')}>
      <Handle type="target" position={Position.Left} id="in" className="wf-handle" />
      <span className={cn('grid h-9 w-9 shrink-0 place-items-center rounded-xl', t.tile, t.text)}><Icon className="h-[18px] w-[18px]" strokeWidth={1.9} /></span>
      <span className="min-w-0 flex-1 text-start">
        <span className="line-clamp-2 block text-[13px] font-semibold leading-[1.2] tracking-[-0.01em] text-fg">{data.name}</span>
        <span className="mt-0.5 block truncate text-[11.5px] text-muted">{nodeTypeLabel(data.type)}</span>
      </span>
      {data.status === 'done' && <span className="wf-done grid h-4 w-4 place-items-center rounded-full bg-primary text-on-primary"><Check className="h-2.5 w-2.5" strokeWidth={3} /></span>}
      {Array.from({ length: data.outs }, (_, i) => (
        <Handle key={i} type="source" position={Position.Right} id={`o${i}`} className="wf-handle" style={{ top: `${((i + 1) / (data.outs + 1)) * 100}%` }} />
      ))}
      {data.hasSubs && <Handle type="target" position={Position.Bottom} id="ai" className="wf-handle wf-handle-ai" />}
    </div>
  )
})

const SubNode = memo(function SubNode({ data }: NodeProps<WfNode>) {
  const Icon = iconFor(data.type)
  const t = tone(data)
  return (
    <div className={cn('wf-sub flex w-[108px] flex-col items-center', `is-${data.status}`, data.selected && 'is-selected')}>
      <Handle type="source" position={Position.Top} id="ai" className="wf-handle wf-handle-ai" />
      <span className={cn('wf-sub-dot grid h-12 w-12 place-items-center rounded-full border', t.text)}><Icon className="h-[18px] w-[18px]" strokeWidth={1.9} /></span>
      <span className="wf-sub-label mt-1.5 line-clamp-2 text-center text-[11.5px] font-medium leading-tight text-fg">{data.name}</span>
    </div>
  )
})

function WfEdgeView({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data }: EdgeProps<WfEdge>) {
  const reduce = useReducedMotion()
  const { t } = useI18n()
  const d = data!
  const [path, lx, ly] = d.back
    ? getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, borderRadius: 18, offset: 22 })
    : getBezierPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition })
  // Error outputs are many and similar: label them only when the replay actually takes one.
  const showLabel = d.role === 'branch' || d.role === 'fallback' || (d.role === 'error' && (d.status === 'flow' || d.status === 'done'))
  const text = d.role === 'error' ? t('wf.edge.error') : d.role === 'fallback' ? t('wf.edge.fallback')
    : d.label === 'true' ? t('wf.edge.yes') : d.label === 'false' ? t('wf.edge.no') : d.label
  return (
    <>
      <BaseEdge id={id} path={path} className={cn('wf-edge', `role-${d.role}`, `is-${d.status}`)} />
      {d.status === 'flow' && !reduce && (
        <circle r={4.5} className={cn('wf-pulse', `role-${d.role}`)}>
          <animateMotion dur="0.85s" repeatCount="indefinite" path={path} keyPoints="0;1" keyTimes="0;1" calcMode="spline" keySplines="0.16 1 0.3 1" />
        </circle>
      )}
      {showLabel && (
        <EdgeLabelRenderer>
          <div className={cn('wf-edge-label nodrag nopan', `role-${d.role}`, `is-${d.status}`)}
            style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)` }}>{text}</div>
        </EdgeLabelRenderer>
      )}
    </>
  )
}

const nodeTypes = { wf: MainNode, sub: SubNode }
const edgeTypes = { wf: WfEdgeView }

export interface GraphProps {
  m: Model
  nodeStatus: (id: string) => NodeStatus
  edgeStatus: (key: string) => EdgeStatus
  selected: string | null
  onSelect: (id: string) => void
  /** Node the replay is on; the camera keeps it in view at a readable zoom. */
  focus?: string | null
  /** Nodes on the chosen path: the opening frame is built around them. */
  path?: string[]
  phase?: 'idle' | 'run' | 'done'
  /** The node panel covers the right side of the stage on wide screens. */
  panelOpen?: boolean
  className?: string
}

// Below this zoom node names drop under ~11 px and stop being readable.
const readZoom = (w: number) => (w < 640 ? 0.78 : 0.86)
const PAD = { l: 64, r: 28, t: 56, b: 28 }

export function WorkflowGraph({ m, nodeStatus, edgeStatus, selected, onSelect, focus, path, phase = 'idle', panelOpen, className }: GraphProps) {
  const { t } = useI18n()
  const outs = useMemo(() => {
    const o = new Map<string, number>()
    for (const e of m.edges) if (e.branch >= 0) o.set(e.from, Math.max(o.get(e.from) ?? 1, e.branch + 1))
    return o
  }, [m])
  const hasSubs = useMemo(() => new Set(m.parentOf.values()), [m])

  const nodes: WfNode[] = useMemo(() => m.g.nodes.map((n) => {
    const sub = isSub(m, n.id)
    return {
      id: n.id, type: sub ? 'sub' : 'wf', position: { x: sub ? n.x + 36 : n.x, y: n.y }, draggable: false,
      width: sub ? 108 : W, height: sub ? 84 : Math.max(62, (outs.get(n.id) ?? 1) * 15 + 10),
      data: { name: n.id, type: n.type, kind: n.kind, err: m.errNodes.has(n.id), status: nodeStatus(n.id), selected: selected === n.id, outs: outs.get(n.id) ?? 1, hasSubs: hasSubs.has(n.id) },
      ariaLabel: `${n.id}, ${nodeTypeLabel(n.type)}`,
    }
  }), [m, nodeStatus, selected, outs, hasSubs])

  const edges: WfEdge[] = useMemo(() => m.edges.map((e) => {
    const a = m.byId.get(e.from)!
    const b = m.byId.get(e.to)!
    return {
      id: e.key, source: e.from, target: e.to, type: 'wf',
      sourceHandle: e.role === 'ai' ? 'ai' : `o${e.branch}`, targetHandle: e.role === 'ai' ? 'ai' : 'in',
      zIndex: e.role === 'error' || e.role === 'fallback' ? 0 : 1,
      data: { role: e.role, label: e.label, status: edgeStatus(e.key), back: e.role !== 'ai' && b.x <= a.x + 40 },
    }
  }), [m, edgeStatus])

  // ---------------------------------------------------------------- camera
  // Opening frame: the chosen path at a readable zoom. If it does not fit, start on the trigger and let the
  // camera lead the run. While running it only moves when the active node leaves the reading band. When the
  // run ends it pulls back over the whole lit path. Once the user pans or zooms, it stops following.
  const box = useRef<HTMLDivElement>(null)
  const inst = useRef<ReactFlowInstance<WfNode, WfEdge> | null>(null)
  const userMoved = useRef(false)
  const reduce = useReducedMotion()
  const sizeOf = (id: string) => {
    const n = m.byId.get(id)!
    return isSub(m, id) ? { x: n.x + 36, y: n.y, w: 108, h: 84 } : { x: n.x, y: n.y, w: W, h: Math.max(62, (outs.get(id) ?? 1) * 15 + 10) }
  }
  const boundsOf = (ids: string[]) => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
    for (const id of ids) {
      if (!m.byId.has(id)) continue
      const r = sizeOf(id)
      x0 = Math.min(x0, r.x); y0 = Math.min(y0, r.y); x1 = Math.max(x1, r.x + r.w); y1 = Math.max(y1, r.y + r.h)
    }
    return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 }
  }
  const pathIds = path && path.length ? path : m.g.nodes.map((n) => n.id)
  const safeRight = (cw: number) => cw - (panelOpen && cw >= 640 ? 384 : PAD.r)

  const frame = (kind: 'idle' | 'run' | 'done', animate: boolean) => {
    const el = box.current
    const i = inst.current
    if (!el || !i || !el.clientWidth) return
    const cw = el.clientWidth
    const ch = el.clientHeight
    const dur = animate && !reduce ? (kind === 'done' ? 1100 : 700) : 0
    const read = readZoom(cw)
    const b = boundsOf(pathIds)
    const availW = safeRight(cw) - PAD.l
    const availH = ch - PAD.t - PAD.b
    const fit = Math.min(availW / b.w, availH / b.h, 1.05)

    if (kind === 'done') {
      if (fit >= read) return frame('idle', animate)
      void i.setViewport({ x: PAD.l + (availW - b.w * fit) / 2 - b.x0 * fit, y: PAD.t + (availH - b.h * fit) / 2 - b.y0 * fit, zoom: fit }, { duration: dur })
      return
    }
    if (kind === 'run' && focus && m.byId.has(focus)) {
      const vp = i.getViewport()
      const z = Math.max(vp.zoom, read)
      const r = sizeOf(focus)
      const sx = r.x * z + vp.x
      const sy = r.y * z + vp.y
      const band = PAD.l + availW * 0.72
      const inX = vp.zoom >= read && sx >= PAD.l && sx + r.w * z <= band
      const inY = sy >= PAD.t - 20 && sy + r.h * z <= ch - PAD.b
      if (inX && inY) return
      const x = inX ? vp.x : PAD.l + availW * 0.36 - (r.x + r.w / 2) * z
      const y = inY && vp.zoom >= read ? vp.y : ch * 0.46 - (r.y + r.h / 2) * z
      void i.setViewport({ x, y, zoom: z }, { duration: dur })
      return
    }
    // idle: whole path if it is readable, otherwise open on the start at reading zoom
    const z = fit >= read ? fit : read
    const x = fit >= read ? PAD.l + (availW - b.w * z) / 2 - b.x0 * z : PAD.l + 8 - b.x0 * z
    // Centre the path vertically; if it is taller than the stage, keep the start node in view.
    let y = PAD.t + (availH - b.h * z) / 2 - b.y0 * z
    if (b.h * z > availH) {
      const start = sizeOf(pathIds.find((id) => m.byId.has(id))!)
      const lo = ch - PAD.b - (start.y + start.h) * z - 24
      const hi = PAD.t - start.y * z + 24
      y = Math.min(hi, Math.max(lo, y))
    }
    void i.setViewport({ x, y, zoom: z }, { duration: dur })
  }
  const frameRef = useRef(frame)
  frameRef.current = frame
  const phaseRef = useRef(phase)
  phaseRef.current = phase

  // Re-frame on resize (first layout, window resize, rotation) without animation.
  useEffect(() => {
    const el = box.current
    if (!el) return
    let raf = 0
    const ro = new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => frameRef.current(phaseRef.current, false)) })
    ro.observe(el)
    return () => { ro.disconnect(); cancelAnimationFrame(raf) }
  }, [m.id])
  const handBack = () => { userMoved.current = true }

  // A new path or a reset hands the camera back.
  const pathKey = pathIds.join('|')
  useEffect(() => {
    if (phase === 'idle') { userMoved.current = false; frameRef.current('idle', true) }
  }, [phase, pathKey])
  useEffect(() => {
    if (phase === 'run' && !userMoved.current) frameRef.current('run', true)
  }, [focus, phase, panelOpen])
  useEffect(() => {
    if (phase === 'done' && !userMoved.current) frameRef.current('done', true)
  }, [phase])

  return (
    <div ref={box} className={cn('wf-canvas h-full w-full', className)} dir="ltr">
      <ReactFlow key={m.id} onInit={(i) => { inst.current = i; requestAnimationFrame(() => frameRef.current(phaseRef.current, false)) }}
        onMoveStart={(e) => { if (e) userMoved.current = true }}
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
        fitViewOptions={FIT} minZoom={0.12} maxZoom={1.8} onlyRenderVisibleElements
        nodesDraggable={false} nodesConnectable={false} elementsSelectable={false} edgesFocusable={false}
        zoomOnScroll={false} preventScrolling={false} panOnScroll={false} zoomOnDoubleClick={false}
        onNodeClick={(_, n) => onSelect(n.id)} proOptions={{ hideAttribution: true }} aria-label={t('wf.graphLabel')}>
        <Background gap={22} size={1.2} />
        <Controls showInteractive={false} position="top-left" onZoomIn={handBack} onZoomOut={handBack} onFitView={handBack} />
      </ReactFlow>
    </div>
  )
}
