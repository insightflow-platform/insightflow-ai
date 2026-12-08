import { useEffect, useRef } from 'react'

/**
 * Each app page gets its own living visual in the header: a radar sweep for risks, a heartbeat for health,
 * a forecast cone for predictions, and so on. One canvas, one draw function per variant, paused when off screen.
 */
export type Variant =
  | 'orbit' | 'wave' | 'forecast' | 'branches' | 'radar' | 'constellation' | 'seismo' | 'approvals' | 'rise'
  | 'pipes' | 'ecg' | 'neural' | 'streams' | 'sphere' | 'bars' | 'shield' | 'timeline' | 'people' | 'gears'

export const ROUTE_VARIANT: Record<string, Variant> = {
  '/app': 'orbit', '/app/analyst': 'wave', '/app/predictive': 'forecast', '/app/whatif': 'branches', '/app/risks': 'radar',
  '/app/customers': 'constellation', '/app/incidents': 'seismo', '/app/approvals': 'approvals', '/app/impact': 'rise',
  '/app/automation': 'pipes', '/app/health': 'ecg', '/app/models': 'neural', '/app/data': 'streams', '/app/knowledge': 'sphere',
  '/app/reports': 'bars', '/app/security': 'shield', '/app/audit': 'timeline', '/app/users': 'people', '/app/settings': 'gears',
}

type Col = Record<'p' | 'c' | 'u' | 'ok' | 'warn' | 'crit' | 'fg', string>
type Draw = (g: CanvasRenderingContext2D, w: number, h: number, t: number, c: Col) => void
const rgba = (c: string, a: number) => `rgb(${c} / ${a})`
const TAU = Math.PI * 2
// Deterministic pseudo-random so shapes stay stable between frames.
const rnd = (i: number) => { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x) }
const noise = (x: number) => Math.sin(x) * 0.5 + Math.sin(x * 2.3 + 1.7) * 0.3 + Math.sin(x * 5.1 + 0.3) * 0.2

function glowDot(g: CanvasRenderingContext2D, x: number, y: number, r: number, col: string, a = 1) {
  const gr = g.createRadialGradient(x, y, 0, x, y, r * 4)
  gr.addColorStop(0, rgba(col, 0.55 * a)); gr.addColorStop(1, rgba(col, 0))
  g.fillStyle = gr; g.beginPath(); g.arc(x, y, r * 4, 0, TAU); g.fill()
  g.fillStyle = rgba(col, a); g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill()
}
function line(g: CanvasRenderingContext2D, pts: [number, number][], col: string, a: number, wdt = 1.5, glow = 0) {
  if (pts.length < 2) return
  g.save(); g.strokeStyle = rgba(col, a); g.lineWidth = wdt; g.lineJoin = 'round'; g.lineCap = 'round'
  if (glow) { g.shadowColor = rgba(col, 0.8); g.shadowBlur = glow }
  g.beginPath(); g.moveTo(pts[0][0], pts[0][1]); for (const [x, y] of pts.slice(1)) g.lineTo(x, y); g.stroke(); g.restore()
}

const D: Record<Variant, Draw> = {
  orbit(g, w, h, t, c) {
    const cx = w * 0.62, cy = h / 2, R = Math.min(w * 0.36, h * 1.1)
    glowDot(g, cx, cy, 7 + Math.sin(t * 2) * 1.5, c.p)
    ;[[1, 0.32, 0.25, c.c], [0.72, 0.42, -0.4, c.u], [0.48, 0.5, 0.6, c.p]].forEach(([k, sq, rot, col], i) => {
      const rx = R * (k as number), ry = rx * (sq as number)
      g.save(); g.translate(cx, cy); g.rotate(rot as number)
      g.strokeStyle = rgba(col as string, 0.22); g.lineWidth = 1; g.beginPath(); g.ellipse(0, 0, rx, ry, 0, 0, TAU); g.stroke()
      for (let j = 0; j < 3; j++) {
        const a = t * (0.5 + i * 0.25) + (j * TAU) / 3
        for (let s = 8; s >= 0; s--) { const b = a - s * 0.06; glowDot(g, Math.cos(b) * rx, Math.sin(b) * ry, 2.6 - s * 0.25, col as string, s ? 0.12 : 1) }
      }
      g.restore()
    })
  },
  wave(g, w, h, t, c) {
    const cols = [c.c, c.u, c.p]
    cols.forEach((col, k) => {
      const pts: [number, number][] = []
      for (let x = 0; x <= w; x += 4) {
        const env = Math.sin((x / w) * Math.PI) ** 2
        pts.push([x, h / 2 + env * h * 0.32 * Math.sin(x * (0.018 + k * 0.006) - t * (2.4 + k * 0.7) + k) * (0.6 + 0.4 * Math.sin(t * 1.3 + k))])
      }
      line(g, pts, col, 0.85, 2, 12)
    })
    for (let i = 0; i < 18; i++) { const p = (t * 0.25 + rnd(i)) % 1; glowDot(g, w * (0.2 + p * 0.8), h * (0.2 + rnd(i + 9) * 0.6), 1.3, cols[i % 3], 1 - p) }
  },
  forecast(g, w, h, t, c) {
    const split = w * 0.58, prog = Math.min(1, (t % 7) / 4.5)
    const y = (x: number) => h * 0.62 - (x / w) * h * 0.25 + noise(x * 0.04) * h * 0.12
    g.strokeStyle = rgba(c.fg, 0.06); for (let i = 1; i < 5; i++) { g.beginPath(); g.moveTo(0, (h * i) / 5); g.lineTo(w, (h * i) / 5); g.stroke() }
    const hist: [number, number][] = []; for (let x = 0; x <= split * Math.min(1, prog * 1.6); x += 4) hist.push([x, y(x)])
    line(g, hist, c.c, 1, 2, 10)
    const fp = Math.max(0, prog * 1.6 - 1) / 0.6
    if (fp > 0) {
      const end = split + (w - split) * Math.min(1, fp), y0 = y(split)
      g.beginPath(); g.moveTo(split, y0)
      for (let x = split; x <= end; x += 4) { const k = (x - split) / (w - split); g.lineTo(x, y0 - k * h * 0.18 - k * k * h * 0.22) }
      for (let x = end; x >= split; x -= 4) { const k = (x - split) / (w - split); g.lineTo(x, y0 - k * h * 0.18 + k * k * h * 0.22) }
      const gr = g.createLinearGradient(split, 0, w, 0); gr.addColorStop(0, rgba(c.u, 0.35)); gr.addColorStop(1, rgba(c.u, 0.05)); g.fillStyle = gr; g.fill()
      const mid: [number, number][] = []; for (let x = split; x <= end; x += 4) mid.push([x, y0 - ((x - split) / (w - split)) * h * 0.18])
      g.setLineDash([5, 5]); line(g, mid, c.u, 1, 2, 8); g.setLineDash([])
      glowDot(g, end, y0 - ((end - split) / (w - split)) * h * 0.18, 3, c.u)
    }
    g.strokeStyle = rgba(c.fg, 0.25); g.setLineDash([2, 4]); g.beginPath(); g.moveTo(split, 8); g.lineTo(split, h - 8); g.stroke(); g.setLineDash([])
    if (hist.length) glowDot(g, hist[hist.length - 1][0], hist[hist.length - 1][1], 3, c.c)
  },
  branches(g, w, h, t, c) {
    const x0 = w * 0.08, y0 = h / 2, cols = [c.ok, c.c, c.p, c.u, c.warn]
    cols.forEach((col, i) => {
      const ey = h * (0.12 + i * 0.19) + Math.sin(t * 1.2 + i) * h * 0.06, ex = w * 0.96
      const bez = (k: number): [number, number] => { const m = 1 - k; return [m * m * m * x0 + 3 * m * m * k * w * 0.45 + 3 * m * k * k * w * 0.55 + k * k * k * ex, m * m * m * y0 + 3 * m * m * k * y0 + 3 * m * k * k * ey + k * k * k * ey] }
      const pts: [number, number][] = []; for (let k = 0; k <= 1.001; k += 0.03) pts.push(bez(k))
      line(g, pts, col, 0.45, 1.5)
      for (let j = 0; j < 3; j++) { const k = (t * 0.3 + j / 3 + i * 0.13) % 1; const [px, py] = bez(k); glowDot(g, px, py, 2, col, Math.sin(k * Math.PI)) }
      glowDot(g, ex, ey, 3.5, col)
    })
    glowDot(g, x0, y0, 5 + Math.sin(t * 3), c.fg)
  },
  radar(g, w, h, t, c) {
    const cx = w * 0.62, cy = h / 2, R = Math.min(h * 0.46, w * 0.3)
    g.strokeStyle = rgba(c.ok, 0.25); for (let i = 1; i <= 4; i++) { g.beginPath(); g.arc(cx, cy, (R * i) / 4, 0, TAU); g.stroke() }
    g.beginPath(); g.moveTo(cx - R, cy); g.lineTo(cx + R, cy); g.moveTo(cx, cy - R); g.lineTo(cx, cy + R); g.stroke()
    const a = (t * 1.4) % TAU
    for (let s = 0; s < 30; s++) { g.fillStyle = rgba(c.ok, 0.16 * (1 - s / 30)); g.beginPath(); g.moveTo(cx, cy); g.arc(cx, cy, R, a - (s + 1) * 0.025, a - s * 0.025); g.fill() }
    line(g, [[cx, cy], [cx + Math.cos(a) * R, cy + Math.sin(a) * R]], c.ok, 0.9, 1.5, 10)
    for (let i = 0; i < 9; i++) {
      const ba = rnd(i) * TAU, br = R * (0.25 + rnd(i + 3) * 0.7), since = (a - ba + TAU * 2) % TAU
      const life = Math.max(0, 1 - since / 2.5), col = i < 2 ? c.crit : i < 4 ? c.warn : c.ok
      glowDot(g, cx + Math.cos(ba) * br, cy + Math.sin(ba) * br, 2.6, col, 0.15 + life * 0.85)
    }
  },
  constellation(g, w, h, t, c) {
    const cols = [c.c, c.u, c.ok], pts: [number, number, string][] = []
    for (let i = 0; i < 42; i++) {
      const k = i % 3, cx = w * (0.3 + k * 0.25), cy = h * (0.5 + (k === 1 ? -0.1 : 0.1))
      const r = h * 0.35 * Math.sqrt(rnd(i)), a = rnd(i + 50) * TAU + t * 0.15 * (k % 2 ? 1 : -1)
      pts.push([cx + Math.cos(a) * r * 1.4, cy + Math.sin(a) * r, cols[k]])
    }
    for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
      const d = Math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]); if (d < 46) line(g, [[pts[i][0], pts[i][1]], [pts[j][0], pts[j][1]]], pts[i][2], 0.3 * (1 - d / 46), 1)
    }
    pts.forEach(([x, y, col], i) => glowDot(g, x, y, 1.6 + rnd(i + 7) * 1.4, col, 0.6 + 0.4 * Math.sin(t * 2 + i)))
  },
  seismo(g, w, h, t, c) {
    const pts: [number, number][] = [], spikes: [number, number][] = []
    for (let x = 0; x <= w; x += 3) {
      const u = x * 0.05 + t * 6, cyc = (u % 60) / 60, spike = Math.exp(-(((cyc - 0.5) * 30) ** 2))
      const yy = h / 2 + noise(u) * h * 0.08 + Math.sin(u * 3.7) * spike * h * 0.38
      pts.push([x, yy]); if (spike > 0.98 && x > w * 0.1) spikes.push([x, yy])
    }
    line(g, pts, c.c, 0.9, 1.6, 8)
    spikes.forEach(([x]) => { g.fillStyle = rgba(c.crit, 0.12); g.fillRect(x - 18, 0, 36, h); glowDot(g, x, h * 0.12, 3, c.crit) })
    glowDot(g, w - 4, pts[pts.length - 1][1], 3, c.c)
  },
  approvals(g, w, h, t, c) {
    const n = 6, cy = h / 2, gap = (w * 0.8) / (n - 1), x0 = w * 0.12, k = (t * 0.5) % (n + 1.5)
    line(g, [[x0, cy], [x0 + gap * (n - 1), cy]], c.fg, 0.12, 2)
    line(g, [[x0, cy], [x0 + gap * Math.min(n - 1, k), cy]], c.ok, 0.8, 2, 10)
    for (let i = 0; i < n; i++) {
      const x = x0 + gap * i, done = k >= i, r = 11
      g.strokeStyle = rgba(done ? c.ok : c.fg, done ? 0.9 : 0.25); g.lineWidth = 2; g.beginPath(); g.arc(x, cy, r, 0, TAU); g.stroke()
      if (done) {
        const p = Math.min(1, (k - i) * 3); g.fillStyle = rgba(c.ok, 0.18); g.beginPath(); g.arc(x, cy, r + (1 - p) * 10, 0, TAU); g.fill()
        line(g, [[x - 5, cy], [x - 1.5, cy + 4], [x + 5.5, cy - 4.5]], c.ok, p, 2.2)
      }
    }
  },
  rise(g, w, h, t, c) {
    const n = 14, bw = (w * 0.86) / n
    for (let i = 0; i < n; i++) {
      const v = 0.25 + (i / n) * 0.55 + Math.sin(t * 1.5 + i * 0.6) * 0.08, bh = v * h * 0.82, x = w * 0.07 + i * bw
      const gr = g.createLinearGradient(0, h - bh, 0, h); gr.addColorStop(0, rgba(i > n - 4 ? c.ok : c.c, 0.85)); gr.addColorStop(1, rgba(c.p, 0.05))
      g.fillStyle = gr; g.beginPath(); g.roundRect(x, h - bh, bw * 0.62, bh, 4); g.fill()
    }
    for (let i = 0; i < 14; i++) { const p = (t * 0.22 + rnd(i)) % 1; glowDot(g, w * (0.1 + rnd(i + 4) * 0.85), h * (1 - p), 2, c.warn, Math.sin(p * Math.PI)) }
  },
  pipes(g, w, h, t, c) {
    const N: [number, number][] = [[0.08, 0.5], [0.3, 0.22], [0.3, 0.78], [0.55, 0.5], [0.76, 0.25], [0.76, 0.75], [0.94, 0.5]].map(([x, y]) => [x * w, y * h])
    const E = [[0, 1], [0, 2], [1, 3], [2, 3], [3, 4], [3, 5], [4, 6], [5, 6]], cols = [c.c, c.p, c.u]
    E.forEach(([a, b], i) => {
      const [x1, y1] = N[a], [x2, y2] = N[b], mx = (x1 + x2) / 2
      const at = (k: number): [number, number] => { const m = 1 - k; return [m * m * m * x1 + 3 * m * m * k * mx + 3 * m * k * k * mx + k * k * k * x2, m * m * m * y1 + 3 * m * m * k * y1 + 3 * m * k * k * y2 + k * k * k * y2] }
      const pts: [number, number][] = []; for (let k = 0; k <= 1.001; k += 0.05) pts.push(at(k))
      line(g, pts, cols[i % 3], 0.3, 2)
      for (let j = 0; j < 2; j++) { const k = (t * 0.45 + j / 2 + i * 0.17) % 1; const [px, py] = at(k); glowDot(g, px, py, 2.4, cols[i % 3]) }
    })
    N.forEach(([x, y], i) => { g.fillStyle = rgba(c.fg, 0.08); g.strokeStyle = rgba(cols[i % 3], 0.8); g.lineWidth = 1.5; g.beginPath(); g.roundRect(x - 12, y - 12, 24, 24, 7); g.fill(); g.stroke(); glowDot(g, x, y, 2.5 + Math.sin(t * 3 + i), cols[i % 3]) })
  },
  ecg(g, w, h, t, c) {
    const beat = (u: number) => { const p = ((u % 1) + 1) % 1; return p < 0.1 ? Math.sin(p * 31.4) * 0.12 : p < 0.16 ? -(p - 0.1) * 3 : p < 0.2 ? (p - 0.16) * 24 - 0.18 : p < 0.25 ? 0.78 - (p - 0.2) * 22 : p < 0.3 ? -0.32 + (p - 0.25) * 6.4 : p > 0.45 && p < 0.6 ? Math.sin((p - 0.45) * 20.9) * 0.16 : 0 }
    const head = (t * 0.32) % 1, pts: [number, number][] = []
    for (let x = 0; x <= w * head; x += 2) pts.push([x, h * 0.55 - beat(x / (w / 3)) * h * 0.55])
    const old: [number, number][] = []; for (let x = w * head + 30; x <= w; x += 2) old.push([x, h * 0.55 - beat(x / (w / 3)) * h * 0.55])
    line(g, old, c.ok, 0.18, 1.5); line(g, pts, c.ok, 1, 2, 12)
    if (pts.length) glowDot(g, pts[pts.length - 1][0], pts[pts.length - 1][1], 3.5, c.ok)
  },
  neural(g, w, h, t, c) {
    const L = [3, 5, 5, 2], cols = [c.c, c.p, c.u, c.ok]
    const pos = L.map((n, i) => Array.from({ length: n }, (_, j) => [w * (0.12 + (i * 0.76) / (L.length - 1)), h * ((j + 1) / (n + 1))] as [number, number]))
    for (let i = 0; i < L.length - 1; i++) pos[i].forEach((a, ai) => pos[i + 1].forEach((b, bi) => {
      line(g, [a, b], c.fg, 0.07, 1)
      const k = (t * 0.7 - i * 0.33 + rnd(ai * 7 + bi + i * 31) * 0.5) % 1
      if (k > 0 && rnd(ai + bi * 3 + i) > 0.45) glowDot(g, a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, 1.6, cols[i + 1], Math.sin(k * Math.PI))
    }))
    pos.forEach((layer, i) => layer.forEach(([x, y], j) => glowDot(g, x, y, 4 + Math.sin(t * 2.5 + i + j) * 1, cols[i])))
  },
  streams(g, w, h, t, c) {
    const dx = w * 0.82, dy = h / 2, cols = [c.c, c.p, c.u, c.ok]
    for (let i = 0; i < 40; i++) {
      const k = (t * (0.18 + rnd(i) * 0.12) + rnd(i + 20)) % 1, sy = h * (0.08 + rnd(i + 40) * 0.84), e = k * k * (3 - 2 * k)
      glowDot(g, w * 0.02 + (dx - w * 0.02) * k, sy + (dy - sy) * e, 1.8, cols[i % 4], Math.min(1, (1 - k) * 3))
    }
    const rw = 26, rh = 8
    for (let i = 0; i < 3; i++) {
      const y = dy - 18 + i * 14; g.fillStyle = rgba(c.p, 0.25 + i * 0.1); g.strokeStyle = rgba(c.p, 0.9); g.lineWidth = 1.5
      g.beginPath(); g.ellipse(dx, y, rw, rh, 0, 0, TAU); g.fill(); g.stroke()
    }
    glowDot(g, dx, dy - 18, 3 + Math.sin(t * 4), c.c)
  },
  sphere(g, w, h, t, c) {
    const cx = w * 0.6, cy = h / 2, R = h * 0.42, P: [number, number, number][] = []
    for (let i = 0; i < 60; i++) {
      const yv = 1 - (i / 59) * 2, r = Math.sqrt(1 - yv * yv), th = i * 2.39996 + t * 0.4
      const x = Math.cos(th) * r, z = Math.sin(th) * r, tilt = 0.4
      P.push([cx + x * R * 1.3, cy + (yv * Math.cos(tilt) - z * Math.sin(tilt)) * R, z])
    }
    for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++) {
      const d = Math.hypot(P[i][0] - P[j][0], P[i][1] - P[j][1]); if (d < 30) line(g, [[P[i][0], P[i][1]], [P[j][0], P[j][1]]], c.u, 0.25 * (1 - d / 30) * (P[i][2] + 1.2) / 2, 1)
    }
    P.forEach(([x, y, z], i) => glowDot(g, x, y, 1 + (z + 1) * 1.1, i % 7 === 0 ? c.c : c.u, 0.25 + (z + 1) * 0.37))
  },
  bars(g, w, h, t, c) {
    const n = 10, cyc = (t % 6) / 6, grow = Math.min(1, cyc * 3), fade = cyc > 0.85 ? 1 - (cyc - 0.85) / 0.15 : 1, bw = (w * 0.8) / n
    const vals = Array.from({ length: n }, (_, i) => 0.25 + rnd(i + Math.floor(t / 6) * 13) * 0.65)
    vals.forEach((v, i) => {
      const k = Math.max(0, Math.min(1, grow * 1.6 - i * 0.06)), bh = v * h * 0.8 * k * (1 - (1 - k) ** 3)
      g.fillStyle = rgba(i % 3 ? c.p : c.c, 0.75 * fade); g.beginPath(); g.roundRect(w * 0.1 + i * bw, h - bh - 4, bw * 0.58, bh, 3); g.fill()
    })
    const pts: [number, number][] = vals.slice(0, Math.max(1, Math.ceil(n * grow))).map((v, i) => [w * 0.1 + i * bw + bw * 0.29, h - 4 - v * h * 0.8 - 10])
    line(g, pts, c.warn, fade, 2, 10); pts.forEach(([x, y]) => glowDot(g, x, y, 2.2, c.warn, fade))
  },
  shield(g, w, h, t, c) {
    const cx = w * 0.62, cy = h / 2, s = h * 0.36
    for (let i = 0; i < 26; i++) for (let j = 0; j < 6; j++) {
      const x = w * 0.05 + i * 22 + (j % 2) * 11, y = 8 + j * 19, d = Math.hypot(x - cx, y - cy), pulse = Math.max(0, 1 - Math.abs(d - ((t * 90) % (w * 0.7))) / 40)
      g.strokeStyle = rgba(c.c, 0.05 + pulse * 0.4); g.beginPath(); for (let k = 0; k < 6; k++) { const a = (k * TAU) / 6; g[k ? 'lineTo' : 'moveTo'](x + Math.cos(a) * 8, y + Math.sin(a) * 8) } g.closePath(); g.stroke()
    }
    g.save(); g.translate(cx, cy); g.shadowColor = rgba(c.p, 0.9); g.shadowBlur = 18
    g.beginPath(); g.moveTo(0, -s); g.quadraticCurveTo(s * 0.9, -s * 0.8, s * 0.85, -s * 0.55); g.quadraticCurveTo(s * 0.8, s * 0.5, 0, s); g.quadraticCurveTo(-s * 0.8, s * 0.5, -s * 0.85, -s * 0.55); g.quadraticCurveTo(-s * 0.9, -s * 0.8, 0, -s)
    g.fillStyle = rgba(c.p, 0.18); g.fill(); g.strokeStyle = rgba(c.p, 0.95); g.lineWidth = 2; g.stroke(); g.restore()
    g.strokeStyle = rgba(c.c, 0.8); g.lineWidth = 2; g.beginPath(); g.arc(cx, cy, s * 1.35, t * 2, t * 2 + 1.2); g.stroke(); g.beginPath(); g.arc(cx, cy, s * 1.35, t * 2 + Math.PI, t * 2 + Math.PI + 1.2); g.stroke()
    line(g, [[cx - s * 0.3, cy], [cx - s * 0.05, cy + s * 0.25], [cx + s * 0.35, cy - s * 0.25]], c.ok, 1, 2.5, 8)
  },
  timeline(g, w, h, t, c) {
    const y = h * 0.55, sp = 46, off = (t * 40) % sp, cols = [c.c, c.p, c.ok, c.warn, c.u]
    line(g, [[0, y], [w, y]], c.fg, 0.15, 1.5)
    for (let i = -1; i < w / sp + 1; i++) {
      const x = w - (i * sp + off), idx = Math.floor((t * 40) / sp) + i, col = cols[((idx % 5) + 5) % 5], up = idx % 2 === 0
      const fresh = Math.max(0, 1 - (w - x) / (w * 0.3))
      line(g, [[x, y], [x, up ? y - 26 : y + 22]], col, 0.4, 1)
      g.fillStyle = rgba(col, 0.15 + fresh * 0.3); g.beginPath(); g.roundRect(x - 2, up ? y - 40 : y + 22, 30 + rnd(idx) * 26, 12, 4); g.fill()
      glowDot(g, x, y, 2.6 + fresh * 2, col, 0.5 + fresh * 0.5)
    }
  },
  people(g, w, h, t, c) {
    const cx = w * 0.6, cy = h / 2, cols = [c.c, c.p, c.u, c.warn]
    glowDot(g, cx, cy, 6, c.warn)
    ;[0.55, 0.95].forEach((k, ring) => {
      const rx = h * k * 1.2, ry = h * k * 0.42
      g.strokeStyle = rgba(c.fg, 0.1); g.beginPath(); g.ellipse(cx, cy, rx, ry, 0, 0, TAU); g.stroke()
      for (let i = 0; i < 4 + ring * 2; i++) {
        const a = t * (ring ? -0.3 : 0.45) + (i * TAU) / (4 + ring * 2), x = cx + Math.cos(a) * rx, y = cy + Math.sin(a) * ry, s = 0.75 + (Math.sin(a) + 1) * 0.2, col = cols[(i + ring) % 4]
        g.fillStyle = rgba(col, 0.9); g.beginPath(); g.arc(x, y - 4 * s, 4 * s, 0, TAU); g.fill()
        g.beginPath(); g.arc(x, y + 6 * s, 7 * s, Math.PI, TAU); g.fill()
      }
    })
  },
  gears(g, w, h, t, c) {
    const gear = (x: number, y: number, r: number, teeth: number, a: number, col: string) => {
      g.save(); g.translate(x, y); g.rotate(a); g.beginPath()
      for (let i = 0; i < teeth * 2; i++) { const rr = i % 2 ? r : r * 1.18, a0 = (i * Math.PI) / teeth; g.lineTo(Math.cos(a0 - 0.12) * rr, Math.sin(a0 - 0.12) * rr); g.lineTo(Math.cos(a0 + 0.12) * rr, Math.sin(a0 + 0.12) * rr) }
      g.closePath(); g.fillStyle = rgba(col, 0.16); g.fill(); g.strokeStyle = rgba(col, 0.9); g.lineWidth = 1.5; g.shadowColor = rgba(col, 0.8); g.shadowBlur = 10; g.stroke()
      g.beginPath(); g.arc(0, 0, r * 0.35, 0, TAU); g.stroke(); g.restore()
    }
    const r1 = h * 0.3, r2 = h * 0.2
    gear(w * 0.55, h * 0.5, r1, 12, t * 0.5, c.p)
    gear(w * 0.55 + r1 + r2 + 4, h * 0.5 - r2 * 0.9, r2, 8, -t * 0.75 + 0.2, c.c)
    gear(w * 0.55 - r1 - r2 * 0.8, h * 0.5 + r2 * 0.6, r2 * 0.8, 7, -t * 0.9, c.u)
  },
}

function readColors(): Col {
  const s = getComputedStyle(document.documentElement)
  const v = (n: string, f: string) => (s.getPropertyValue(n).trim() || f)
  return { p: v('--primary', '128 134 255'), c: v('--cyan', '100 210 255'), u: v('--purple', '192 150 255'), ok: v('--ok', '64 214 108'), warn: v('--warn', '255 200 80'), crit: v('--crit', '255 112 104'), fg: v('--fg', '245 245 247') }
}

export function Signature({ variant, className }: { variant: Variant; className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const g = cv.getContext('2d')
    if (!g) return
    const draw = D[variant] ?? D.orbit
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    let col = readColors(), w = 0, h = 0, raf = 0, visible = true
    const t0 = performance.now()
    const size = () => {
      const r = cv.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1)
      w = r.width; h = r.height; cv.width = Math.max(1, w * dpr); cv.height = Math.max(1, h * dpr); g.setTransform(dpr, 0, 0, dpr, 0, 0)
    }
    const frame = (now: number) => {
      g.clearRect(0, 0, w, h)
      if (w > 10 && h > 10) draw(g, w, h, reduce ? 3 : (now - t0) / 1000, col)
      if (!reduce && visible) raf = requestAnimationFrame(frame)
    }
    const ro = new ResizeObserver(() => { size(); if (reduce) frame(t0) })
    ro.observe(cv)
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting && !document.hidden; cancelAnimationFrame(raf); if (visible) raf = requestAnimationFrame(frame) })
    io.observe(cv)
    // Re-read colours when the theme flips.
    const mo = new MutationObserver(() => { col = readColors() })
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'class'] })
    size(); raf = requestAnimationFrame(frame)
    return () => { cancelAnimationFrame(raf); ro.disconnect(); io.disconnect(); mo.disconnect() }
  }, [variant])
  return <canvas ref={ref} aria-hidden className={className} />
}
