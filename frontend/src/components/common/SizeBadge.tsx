/** Hall size class badge: a fill from the four size tokens plus 1-4 bars (never colour alone). */
import { cn } from '@/lib/utils'

const FILL = [
  '',
  'bg-size-small text-size-small-fg',
  'bg-size-medium text-size-medium-fg',
  'bg-size-mediumhigh text-size-mediumhigh-fg',
  'bg-size-max text-size-max-fg',
]

export function SizeBadge({
  rank,
  label,
  className,
}: {
  rank: number
  label: string
  className?: string
}) {
  if (!rank) return null
  const r = Math.min(4, Math.max(1, rank))
  return (
    <span
      className={cn(
        'inline-flex h-6 items-center gap-1.5 rounded-sm px-2 text-xs font-medium whitespace-nowrap',
        FILL[r],
        className,
      )}
    >
      <span className="inline-flex h-2.5 items-end gap-px" aria-hidden>
        {[1, 2, 3, 4].map((i) => (
          <span
            key={i}
            className={cn('w-[3px] rounded-[1px] bg-current', i > r && 'opacity-30')}
            style={{ height: `${3 + i * 2}px` }}
          />
        ))}
      </span>
      {label}
    </span>
  )
}
