import * as S from '@radix-ui/react-switch'
import { cn } from '../../lib/cn'

export function Switch({ checked, onCheckedChange, className, 'aria-label': ariaLabel, disabled }: {
  checked: boolean
  onCheckedChange: (v: boolean) => void
  className?: string
  'aria-label'?: string
  disabled?: boolean
}) {
  return (
    <S.Root checked={checked} onCheckedChange={onCheckedChange} disabled={disabled} aria-label={ariaLabel} className={cn('relative h-5 w-9 shrink-0 rounded-full border border-line bg-surface transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/60 data-[state=checked]:bg-primary disabled:opacity-50', className)}>
      <S.Thumb className="block h-4 w-4 translate-x-0.5 rounded-full bg-fg shadow transition-transform data-[state=checked]:translate-x-[18px] rtl:-translate-x-0.5 rtl:data-[state=checked]:-translate-x-[18px]" />
    </S.Root>
  )
}
