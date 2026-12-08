import * as S from '@radix-ui/react-select'
import { Check, ChevronDown } from 'lucide-react'
import { cn } from '../../lib/cn'

export interface SelectOption { value: string; label: string }

/** Simple options-based select. Radix forbids empty-string values, so use a sentinel such as 'all'. */
export function Select({ value, onValueChange, options, placeholder, className, 'aria-label': ariaLabel }: {
  value: string
  onValueChange: (v: string) => void
  options: SelectOption[]
  placeholder?: string
  className?: string
  'aria-label'?: string
}) {
  return (
    <S.Root value={value} onValueChange={onValueChange}>
      <S.Trigger aria-label={ariaLabel} className={cn('inline-flex h-9 w-full items-center justify-between gap-2 rounded-lg border border-line bg-bg/60 px-3 text-sm text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/60', className)}>
        <S.Value placeholder={placeholder} />
        <S.Icon><ChevronDown className="h-4 w-4 text-muted" /></S.Icon>
      </S.Trigger>
      <S.Portal>
        <S.Content position="popper" sideOffset={4} className="z-[70] max-h-72 min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-lg border border-line bg-card shadow-2xl">
          <S.Viewport className="p-1">
            {options.map((o) => (
              <S.Item key={o.value} value={o.value} className="relative flex cursor-pointer select-none items-center rounded-md py-1.5 pe-3 ps-7 text-sm text-slate-200 outline-none data-[highlighted]:bg-surface data-[highlighted]:text-fg">
                <S.ItemIndicator className="absolute start-2"><Check className="h-3.5 w-3.5 text-primary" /></S.ItemIndicator>
                <S.ItemText>{o.label}</S.ItemText>
              </S.Item>
            ))}
          </S.Viewport>
        </S.Content>
      </S.Portal>
    </S.Root>
  )
}
