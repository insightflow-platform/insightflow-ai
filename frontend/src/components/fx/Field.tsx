import { useEffect, useRef } from 'react'

/** Ambient star dust behind the app: slow drift, faint links between close motes, a rare shooting star. Pauses when the tab is hidden. */
export function Field() {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const cv = ref.current, g = cv?.getContext('2d')
    if (!cv || !g || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    let w = 0, h = 0, raf = 0, mx = 0, my = 0, col = '128 134 255', col2 = '100 210 255', star = { x: 0, y: 0, life: 0 }
    const read = () => { const s = getComputedStyle(document.documentElement); col = s.getPropertyValue('--primary').trim() || col; col2 = s.getPropertyValue('--cyan').trim() || col2 }
    const P = Array.from({ length: 70 }, () => ({ x: Math.random(), y: Math.random(), z: 0.3 + Math.random() * 0.7, v: 0.00004 + Math.random() * 0.00012, ph: Math.random() * 6.28 }))
    const size = () => { const d = Math.min(2, devicePixelRatio || 1); w = innerWidth; h = innerHeight; cv.width = w * d; cv.height = h * d; g.setTransform(d, 0, 0, d, 0, 0) }
    const move = (e: PointerEvent) => { mx = e.clientX / w - 0.5; my = e.clientY / h - 0.5 }
    const frame = (now: number) => {
      g.clearRect(0, 0, w, h)
      const pts = P.map((p) => { p.y -= p.v * p.z * 16; if (p.y < -0.02) { p.y = 1.02; p.x = Math.random() } return [p.x * w - mx * 30 * p.z, p.y * h - my * 30 * p.z, p.z, p.ph] as const })
      for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
        const d = Math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
        if (d < 120) { g.strokeStyle = `rgb(${col} / ${0.07 * (1 - d / 120)})`; g.beginPath(); g.moveTo(pts[i][0], pts[i][1]); g.lineTo(pts[j][0], pts[j][1]); g.stroke() }
      }
      for (const [x, y, z, ph] of pts) { g.fillStyle = `rgb(${z > 0.7 ? col2 : col} / ${(0.25 + 0.35 * Math.sin(now / 900 + ph) ** 2) * z})`; g.beginPath(); g.arc(x, y, 0.6 + z * 1.4, 0, 6.283); g.fill() }
      if (star.life <= 0 && Math.random() < 0.002) star = { x: Math.random() * w * 0.7, y: Math.random() * h * 0.4, life: 1 }
      if (star.life > 0) {
        star.life -= 0.02; star.x += 9; star.y += 3.5
        const gr = g.createLinearGradient(star.x - 120, star.y - 46, star.x, star.y); gr.addColorStop(0, `rgb(${col2} / 0)`); gr.addColorStop(1, `rgb(${col2} / ${star.life * 0.8})`)
        g.strokeStyle = gr; g.lineWidth = 1.5; g.beginPath(); g.moveTo(star.x - 120, star.y - 46); g.lineTo(star.x, star.y); g.stroke(); g.lineWidth = 1
      }
      raf = requestAnimationFrame(frame)
    }
    const vis = () => { cancelAnimationFrame(raf); if (!document.hidden) raf = requestAnimationFrame(frame) }
    const mo = new MutationObserver(read); mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'class'] })
    read(); size(); raf = requestAnimationFrame(frame)
    addEventListener('resize', size); addEventListener('pointermove', move, { passive: true }); document.addEventListener('visibilitychange', vis)
    return () => { cancelAnimationFrame(raf); mo.disconnect(); removeEventListener('resize', size); removeEventListener('pointermove', move); document.removeEventListener('visibilitychange', vis) }
  }, [])
  return <canvas ref={ref} className="fx-field" aria-hidden />
}
