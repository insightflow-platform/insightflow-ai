import { useRef, type ReactNode } from 'react'
import { useCountUp } from '../Kpi'

// "£34,479", "86%", "1.2k", "12" -> prefix, number, suffix. Anything else (dates, ranges) is shown as is.
const RE = /^([^\d\-]*?)(-?[\d,]*\.?\d+)([^\d]*)$/

function Count({ pre, n, dec, post, grouped }: { pre: string; n: number; dec: number; post: string; grouped: boolean }) {
  const ref = useRef<HTMLSpanElement>(null)
  const v = useCountUp(n, 1300, 0, ref)
  const s = grouped ? v.toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec }) : v.toFixed(dec)
  return <span ref={ref}>{pre}{s}{post}</span>
}

/** Rolls a figure up from zero when it first appears or changes. */
export function CountText({ value }: { value: ReactNode }) {
  if (typeof value !== 'string' && typeof value !== 'number') return <>{value}</>
  const str = String(value).trim(), m = RE.exec(str)
  if (!m || /\d[\s/:-]\d|\d{4}-/.test(str)) return <>{value}</>
  const raw = m[2], n = parseFloat(raw.replace(/,/g, ''))
  if (!isFinite(n)) return <>{value}</>
  const dec = raw.includes('.') ? raw.split('.')[1].length : 0
  return <Count key={str} pre={m[1]} n={n} dec={dec} post={m[3]} grouped={raw.includes(',')} />
}
