import * as S from '@radix-ui/react-slider'
import { cn } from '../../lib/cn'

export function Slider({ value, onValueChange, min = 0, max = 100, step = 1, className, 'aria-label': ariaLabel }: {
  value: number
  onValueChange: (v: number) => void
  min?: number
  max?: number
  step?: number
  className?: string
  'aria-label'?: string
}) {
  return (
    <S.Root value={[value]} onValueChange={(v) => onValueChange(v[0])} min={min} max={max} step={step} className={cn('relative flex h-5 w-full touch-none select-none items-center', className)}>
      <S.Track className="relative h-1.5 grow rounded-full bg-surface"><S.Range className="absolute h-full rounded-full bg-primary" /></S.Track>
      <S.Thumb aria-label={ariaLabel} className="block h-4 w-4 rounded-full border-2 border-primary bg-fg shadow focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/60" />
    </S.Root>
  )
}
