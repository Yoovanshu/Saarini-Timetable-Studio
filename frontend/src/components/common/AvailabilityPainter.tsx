/**
 * Availability painter (spec 11.5): a day x period grid. Click or drag to paint; keys 1-4 choose
 * Preferred, Neutral, Avoid, Unavailable. Quick-fill presets, copy from another owner, a count
 * summary, save and undo. One component serves teachers, halls, classes and the department.
 * Colour is always backed by a pattern and an icon. Depends on: features/master/api,
 * features/settings/useTermApi (periods), lib/term-store (teaching days).
 */
import { Ban, Heart, TriangleAlert } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  type Grid,
  useAllAvailability,
  useAvailability,
  useSaveAvailability,
} from '@/features/master/api'
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

import { ErrorState, Loading } from './States'

export const STATES = ['preferred', 'neutral', 'avoid', 'unavailable'] as const
export type CellState = (typeof STATES)[number]

export const STATE_CLASS: Record<CellState, string> = {
  preferred: 'bg-avail-preferred text-avail-preferred-fg',
  neutral: 'bg-avail-neutral text-avail-neutral-fg border border-border',
  avoid: 'hatch-avoid text-avail-avoid-fg',
  unavailable: 'hatch-unavailable text-avail-unavailable-fg',
}

export function StateIcon({ state, className }: { state: CellState; className?: string }) {
  if (state === 'preferred') return <Heart className={className} aria-hidden />
  if (state === 'avoid') return <TriangleAlert className={className} aria-hidden />
  if (state === 'unavailable') return <Ban className={className} aria-hidden />
  return null
}

function stateOf(grid: Grid, day: number, period: number): CellState {
  return (grid[String(day)]?.[String(period)] as CellState) ?? 'neutral'
}

function withCell(grid: Grid, day: number, period: number, state: CellState): Grid {
  const next: Grid = { ...grid, [day]: { ...(grid[String(day)] ?? {}) } }
  if (state === 'neutral') delete next[String(day)][String(period)]
  else next[String(day)][String(period)] = state
  if (Object.keys(next[String(day)]).length === 0) delete next[String(day)]
  return next
}

function countStates(grid: Grid): Record<string, number> {
  const c: Record<string, number> = { preferred: 0, avoid: 0, unavailable: 0 }
  Object.values(grid).forEach((row) => Object.values(row).forEach((s) => (c[s] = (c[s] ?? 0) + 1)))
  return c
}

export type PainterOwnerOption = { id: number; label: string }

export function AvailabilityPainter({
  ownerType,
  ownerId,
  copyOptions,
}: {
  ownerType: 'teacher' | 'hall' | 'cohort' | 'section' | 'department'
  ownerId: number
  copyOptions?: PainterOwnerOption[]
}) {
  const { term } = useCurrentTerm()
  const template = useTimeTemplate(term?.id)
  const saved = useAvailability(ownerType, ownerId)
  const all = useAllAvailability(ownerType)
  const save = useSaveAvailability(ownerType, ownerId)
  const [draft, setDraft] = useState<Grid>({})
  const [brush, setBrush] = useState<CellState>('unavailable')
  const painting = useRef<CellState | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (saved.data) setDraft(saved.data.grid)
  }, [saved.data])

  const days = useMemo(() => term?.teaching_days ?? [0, 1, 2, 3, 4], [term])
  const periods = template.data?.periods ?? []
  const lunchAfter = Number(template.data?.boundaries.find((b) => b.kind === 'hard')?.after ?? 4)
  const dirty = JSON.stringify(draft) !== JSON.stringify(saved.data?.grid ?? {})

  const paint = useCallback(
    (day: number, period: number, state: CellState) =>
      setDraft((g) => withCell(g, day, period, state)),
    [],
  )

  useEffect(() => {
    const stop = () => (painting.current = null)
    window.addEventListener('pointerup', stop)
    return () => window.removeEventListener('pointerup', stop)
  }, [])

  if (!term) return <p className="text-fg-muted">{copy.painter.noTerm}</p>
  if (template.isLoading || saved.isLoading) return <Loading />
  if (saved.error || template.error) return <ErrorState error={saved.error ?? template.error} />

  const preset = (kind: 'mornings' | 'afternoons' | 'nofri' | 'not6' | 'clear') => {
    let g: Grid = kind === 'clear' ? {} : { ...draft }
    for (const d of days) {
      for (const p of periods) {
        const idx = Number(p.index)
        if (kind === 'mornings' && idx > lunchAfter) g = withCell(g, d, idx, 'unavailable')
        if (kind === 'afternoons' && idx <= lunchAfter) g = withCell(g, d, idx, 'unavailable')
        if (kind === 'nofri' && d === 4) g = withCell(g, d, idx, 'unavailable')
        if (kind === 'not6' && idx > 6) g = withCell(g, d, idx, 'unavailable')
      }
    }
    setDraft(g)
  }

  const onKeyDown = (e: React.KeyboardEvent) => {
    const n = Number(e.key)
    if (n >= 1 && n <= 4) {
      setBrush(STATES[n - 1])
      e.preventDefault()
      return
    }
    const target = e.target as HTMLElement
    const d = Number(target.dataset.day)
    const p = Number(target.dataset.period)
    if (Number.isNaN(d) || Number.isNaN(p)) return
    const di = days.indexOf(d)
    const pi = periods.findIndex((x) => Number(x.index) === p)
    let nd = di
    let np = pi
    if (e.key === 'ArrowRight') np = Math.min(pi + 1, periods.length - 1)
    else if (e.key === 'ArrowLeft') np = Math.max(pi - 1, 0)
    else if (e.key === 'ArrowDown') nd = Math.min(di + 1, days.length - 1)
    else if (e.key === 'ArrowUp') nd = Math.max(di - 1, 0)
    else return
    e.preventDefault()
    rootRef.current
      ?.querySelector<HTMLButtonElement>(
        `[data-day="${days[nd]}"][data-period="${periods[np].index}"]`,
      )
      ?.focus()
  }

  const counts = countStates(draft)
  return (
    <div className="flex flex-col gap-4" onKeyDown={onKeyDown} ref={rootRef}>
      <div className="flex flex-wrap items-center gap-2">
        <div role="radiogroup" aria-label={copy.painter.title} className="flex flex-wrap gap-1.5">
          {STATES.map((s, i) => (
            <button
              key={s}
              type="button"
              role="radio"
              aria-checked={brush === s}
              title={copy.painter.stateHelp[s]}
              onClick={() => setBrush(s)}
              className={cn(
                'flex h-8 items-center gap-2 rounded-full border px-3 text-[13px] font-medium transition-colors',
                brush === s
                  ? 'border-primary bg-selected text-selected-fg'
                  : 'border-input text-fg-muted hover:bg-surface-3',
              )}
            >
              <span className={cn('grid size-4 place-items-center rounded-xs', STATE_CLASS[s])}>
                <StateIcon state={s} className="size-3" />
              </span>
              <span className="tabular text-fg-subtle">{i + 1}</span>
              {copy.painter.states[s]}
            </button>
          ))}
        </div>
      </div>

      <div className="overflow-x-auto">
        <table
          className="border-separate border-spacing-1 text-[12px] select-none"
          aria-label={copy.painter.title}
        >
          <thead>
            <tr>
              <th />
              {periods.map((p) => (
                <th
                  key={String(p.index)}
                  scope="col"
                  className="px-1 text-center font-medium text-fg-muted"
                >
                  <span className="block">{String(p.label)}</span>
                  <span className="block font-normal text-fg-subtle tabular">
                    {String(p.start)}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {days.map((d) => (
              <tr key={d}>
                <th scope="row" className="pr-2 text-left font-medium text-fg-muted">
                  {copy.terms.daysShort[d]}
                </th>
                {periods.map((p) => {
                  const idx = Number(p.index)
                  const st = stateOf(draft, d, idx)
                  return (
                    <td key={idx} className={cn(idx === lunchAfter && 'pr-2')}>
                      <button
                        type="button"
                        data-day={d}
                        data-period={idx}
                        aria-label={copy.painter.cellLabel(
                          copy.terms.days[d],
                          String(p.label),
                          copy.painter.states[st],
                        )}
                        className={cn(
                          'grid h-8 w-11 place-items-center rounded-md transition-[filter] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus enabled:hover:brightness-95',
                          STATE_CLASS[st],
                        )}
                        onPointerDown={(e) => {
                          e.preventDefault()
                          painting.current = st === brush ? 'neutral' : brush
                          paint(d, idx, painting.current)
                        }}
                        onPointerEnter={() => painting.current && paint(d, idx, painting.current)}
                        onKeyDown={(e) => {
                          if (e.key === ' ' || e.key === 'Enter') {
                            e.preventDefault()
                            paint(d, idx, st === brush ? 'neutral' : brush)
                          }
                        }}
                      >
                        <StateIcon state={st} className="size-3.5" />
                      </button>
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="text-[13px] text-fg-muted tabular" aria-live="polite">
        {copy.painter.summary(counts)}
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-fg-muted">{copy.painter.presets}:</span>
        <Button size="sm" variant="outline" onClick={() => preset('mornings')}>
          {copy.painter.presetMornings}
        </Button>
        <Button size="sm" variant="outline" onClick={() => preset('afternoons')}>
          {copy.painter.presetAfternoons}
        </Button>
        <Button size="sm" variant="outline" onClick={() => preset('nofri')}>
          {copy.painter.presetNoFridays}
        </Button>
        <Button size="sm" variant="outline" onClick={() => preset('not6')}>
          {copy.painter.presetNotAfter6}
        </Button>
        <Button size="sm" variant="outline" onClick={() => preset('clear')}>
          {copy.painter.presetClear}
        </Button>
        {copyOptions && copyOptions.length > 0 && (
          <Select
            value=""
            onValueChange={(v) => {
              const src = all.data?.find((g) => g.owner_id === Number(v))
              setDraft(src ? src.grid : {})
            }}
          >
            <SelectTrigger size="sm" className="w-48" aria-label={copy.painter.copyFrom}>
              <SelectValue placeholder={copy.painter.copyFrom} />
            </SelectTrigger>
            <SelectContent>
              {copyOptions
                .filter((o) => o.id !== ownerId)
                .map((o) => (
                  <SelectItem key={o.id} value={String(o.id)}>
                    {o.label}
                  </SelectItem>
                ))}
            </SelectContent>
          </Select>
        )}
      </div>

      <div className="flex items-center gap-3">
        <Button
          disabled={!dirty || save.isPending}
          onClick={() =>
            save.mutate(
              { rev: saved.data?.rev ?? 0, grid: draft },
              {
                onSuccess: () => toast.success(copy.painter.saved),
                onError: (e) => toast.error(errorMessage(e)),
              },
            )
          }
        >
          {save.isPending ? copy.common.saving : copy.common.save}
        </Button>
        {dirty && (
          <>
            <Button variant="subtle" onClick={() => setDraft(saved.data?.grid ?? {})}>
              {copy.painter.revert}
            </Button>
            <span className="text-[13px] text-warning-text">{copy.painter.unsaved}</span>
          </>
        )}
      </div>
    </div>
  )
}

/** A tiny read-only week thumbnail (5 x 10) for tables. */
export function AvailabilityThumb({
  grid,
  days = [0, 1, 2, 3, 4],
  periods = 10,
}: {
  grid: Grid
  days?: number[]
  periods?: number
}) {
  const c = countStates(grid)
  return (
    <span
      className="inline-grid gap-px align-middle"
      style={{ gridTemplateColumns: `repeat(${periods}, 5px)` }}
      role="img"
      aria-label={copy.painter.summary(c)}
    >
      {days.flatMap((d) =>
        Array.from({ length: periods }, (_, i) => {
          const st = stateOf(grid, d, i + 1)
          return (
            <span
              key={`${d}-${i}`}
              className={cn(
                'size-[5px] rounded-[1px]',
                st === 'neutral' && 'bg-surface-3',
                st === 'preferred' && 'bg-success',
                st === 'avoid' && 'bg-warning',
                st === 'unavailable' && 'bg-n-700',
              )}
            />
          )
        }),
      )}
    </span>
  )
}
