/** Multi-select as toggle chips (hall features, required features). */
import { Check } from 'lucide-react'

import { cn } from '@/lib/utils'

export function ChipToggleGroup({
  options,
  value,
  onChange,
  ariaLabel,
  disabled,
}: {
  options: { value: string; label: string }[]
  value: string[]
  onChange: (v: string[]) => void
  ariaLabel: string
  disabled?: boolean
}) {
  return (
    <div role="group" aria-label={ariaLabel} className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const on = value.includes(o.value)
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            disabled={disabled}
            onClick={() => onChange(on ? value.filter((v) => v !== o.value) : [...value, o.value])}
            className={cn(
              'inline-flex h-8 items-center gap-1.5 rounded-sm border px-3 text-[13px] transition-colors',
              on
                ? 'border-transparent bg-selected text-selected-fg'
                : 'border-input text-fg-muted hover:bg-surface-3',
            )}
          >
            {on && <Check className="size-3.5" aria-hidden />}
            {o.label}
          </button>
        )
      })}
    </div>
  )
}
