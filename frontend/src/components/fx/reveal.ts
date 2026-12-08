import { useEffect, useState, type RefObject } from 'react'

/** True once the element is properly on screen (a share of it visible), never before. Used so animations start where they are seen. */
export function useRevealed(ref: RefObject<Element | null>, amount = 0.35) {
  const [seen, setSeen] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!el || seen) return
    const io = new IntersectionObserver(([e]) => {
      // Tall elements may never reach `amount` of their own height: also accept them filling a third of the screen.
      if (e.isIntersecting && (e.intersectionRatio >= amount || e.intersectionRect.height >= window.innerHeight * 0.33)) { setSeen(true); io.disconnect() }
    }, { threshold: [0, 0.1, 0.2, amount, 0.5, 1], rootMargin: '0px 0px -6% 0px' })
    io.observe(el)
    return () => io.disconnect()
  }, [ref, amount, seen])
  return seen
}
