/**
 * Mini week preview (spec 11.5): a small read-only day x period grid. Shows unavailable
 * periods (hatched), fixed times (pins) and, from Phase 4, placed sessions.
 */
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { copy } from '@/lib/copy'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

export type MiniCell = { kind: 'unavailable' | 'pin' | 'placed'; label?: string }

export function MiniWeek({
  cells,
  caption,
}: {
  cells: Record<string, MiniCell>
  caption?: string
}) {
  const { term } = useCurrentTerm()
  const tmpl = useTimeTemplate(term?.id)
  const days = term?.teaching_days ?? [0, 1, 2, 3, 4]
  const periods = tmpl.data?.periods ?? []
  return (
    <figure className="flex flex-col gap-1.5">
      {caption && (
        <figcaption className="text-[13px] font-medium text-fg-muted">{caption}</figcaption>
      )}
      <table
        className="w-full table-fixed border-separate border-spacing-0.5 text-[10px]"
        aria-label={caption ?? copy.offerings.weekPreview}
      >
        <thead>
          <tr>
            <th className="w-7" />
            {periods.map((p) => (
              <th key={String(p.index)} className="font-normal text-fg-subtle">
                {String(p.label)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {days.map((d) => (
            <tr key={d}>
              <th scope="row" className="pr-1 text-left font-normal text-fg-subtle">
                {copy.terms.daysShort[d]}
              </th>
              {periods.map((p) => {
                const c = cells[`${d}-${String(p.index)}`]
                return (
                  <td key={String(p.index)} title={c?.label}>
                    <span
                      className={cn(
                        'block h-4 w-full rounded-[3px]',
                        !c && 'bg-surface-3',
                        c?.kind === 'unavailable' && 'hatch-unavailable',
                        c?.kind === 'pin' && 'bg-pinned',
                        c?.kind === 'placed' && 'bg-primary',
                      )}
                    />
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}
