/** One row of single-choice filter chips, each with a count (Courses page). */
import { cn } from '@/lib/utils'

export function FilterChips({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: { value: string; label: string; count: number }[]
  value: string
  onChange: (v: string) => void
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-1.5">
      <span className="mr-1 w-12 text-[13px] text-fg-muted">{label}</span>
      {options.map((o) => {
        const on = o.value === value
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(o.value)}
            className={cn(
              'inline-flex h-8 items-center gap-1.5 rounded-sm border px-3 text-[13px] transition-colors',
              on
                ? 'border-transparent bg-selected text-selected-fg'
                : 'border-input text-fg-muted hover:bg-surface-3',
            )}
          >
            {o.label}
            <span className="tabular">{o.count}</span>
          </button>
        )
      })}
    </div>
  )
}
