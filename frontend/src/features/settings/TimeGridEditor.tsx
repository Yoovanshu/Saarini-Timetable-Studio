/**
 * Edit a term's periods with a live visual preview of the day. Short breaks show as thin gaps,
 * long ones (lunch) as a labelled band. Used by the setup wizard (step 4) and Settings.
 * Depends on: useTermApi, lib/timegrid.
 */
import { Plus, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { boundaryKind, checkPeriods, type PeriodDraft, toMinutes } from '@/lib/timegrid'
import { cn } from '@/lib/utils'

import { useSaveTimeTemplate, useTimeTemplate } from './useTermApi'

export function TimeGridEditor({
  termId,
  mode,
  onSaved,
}: {
  termId: number
  mode: 'wizard' | 'settings'
  onSaved?: () => void
}) {
  const { data, isLoading, error, refetch } = useTimeTemplate(termId)
  const save = useSaveTimeTemplate(termId)
  const [rows, setRows] = useState<PeriodDraft[]>([])
  const [shortMax, setShortMax] = useState(10)
  const [allowDoubles, setAllowDoubles] = useState(true)

  useEffect(() => {
    if (!data) return
    setRows(
      data.periods.map((p) => ({
        label: String(p.label),
        start: String(p.start),
        end: String(p.end),
      })),
    )
    setShortMax(data.short_break_max)
    setAllowDoubles(data.allow_soft_boundary_doubles)
  }, [data])

  const issues = useMemo(() => checkPeriods(rows), [rows])
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />

  const issueFor = (row: number, field: 'start' | 'end') => {
    const i = issues.find((x) => x.row === row && x.field === field)
    if (!i) return ''
    return i.kind === 'invalid'
      ? copy.timeGrid.invalidTime
      : i.kind === 'order'
        ? copy.timeGrid.endBeforeStart
        : copy.timeGrid.overlap
  }
  const setRow = (i: number, patch: Partial<PeriodDraft>) =>
    setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  const addRow = () => {
    const last = rows[rows.length - 1]
    const start = last ? (toMinutes(last.end) ?? 540) : 540
    const hh = (m: number) =>
      `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
    setRows([
      ...rows,
      { label: `P${rows.length + 1}`, start: hh(start), end: hh(Math.min(start + 55, 1439)) },
    ])
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (issues.length) return
    save.mutate(
      {
        rev: data.rev,
        periods: rows.map((r, i) => ({
          label: r.label.trim() || `P${i + 1}`,
          start: r.start.trim(),
          end: r.end.trim(),
        })),
        short_break_max: shortMax,
        allow_soft_boundary_doubles: allowDoubles,
      },
      {
        onSuccess: () => {
          if (mode === 'settings') toast.success(copy.timeGrid.saved)
          onSaved?.()
        },
        onError: (err) => toast.error(errorMessage(err)),
      },
    )
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <DayPreview rows={rows} shortMax={shortMax} />
      <fieldset className="grid gap-8 xl:grid-cols-[minmax(0,520px)_minmax(0,1fr)]">
        <div className="overflow-x-auto">
          <table className="w-full text-sm tabular">
            <thead>
              <tr className="text-left text-fg-muted">
                <th className="py-2 pr-2 font-medium">{copy.timeGrid.period}</th>
                <th className="py-2 pr-2 font-medium">{copy.timeGrid.label}</th>
                <th className="py-2 pr-2 font-medium">{copy.timeGrid.start}</th>
                <th className="py-2 pr-2 font-medium">{copy.timeGrid.end}</th>
                <th className="w-10" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const startErr = issueFor(i, 'start')
                const endErr = issueFor(i, 'end')
                return (
                  <tr key={i} className="align-top">
                    <td className="py-1.5 pr-2 pt-3.5 text-fg-muted">{i + 1}</td>
                    <td className="py-1.5 pr-2">
                      <Input
                        className="w-20"
                        value={r.label}
                        maxLength={16}
                        aria-label={`${copy.timeGrid.label} ${i + 1}`}
                        onChange={(e) => setRow(i, { label: e.target.value })}
                      />
                    </td>
                    <td className="py-1.5 pr-2">
                      <Input
                        className="w-24"
                        value={r.start}
                        inputMode="numeric"
                        aria-label={`${copy.timeGrid.start} ${i + 1}`}
                        aria-invalid={startErr ? true : undefined}
                        title={startErr || undefined}
                        onChange={(e) => setRow(i, { start: e.target.value })}
                      />
                      {startErr && <p className="mt-1 text-xs text-clash-text">{startErr}</p>}
                    </td>
                    <td className="py-1.5 pr-2">
                      <Input
                        className="w-24"
                        value={r.end}
                        inputMode="numeric"
                        aria-label={`${copy.timeGrid.end} ${i + 1}`}
                        aria-invalid={endErr ? true : undefined}
                        onChange={(e) => setRow(i, { end: e.target.value })}
                      />
                      {endErr && <p className="mt-1 text-xs text-clash-text">{endErr}</p>}
                    </td>
                    <td className="py-1.5">
                      <Button
                        type="button"
                        variant="subtle"
                        size="icon-sm"
                        aria-label={`${copy.timeGrid.removePeriod} (${i + 1})`}
                        disabled={rows.length <= 1}
                        onClick={() => setRows(rows.filter((_, j) => j !== i))}
                      >
                        <X />
                      </Button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {rows.length < 16 && (
            <Button type="button" variant="ghost" size="sm" className="mt-2" onClick={addRow}>
              <Plus />
              {copy.timeGrid.addPeriod}
            </Button>
          )}
        </div>
        <div className="flex flex-col gap-6">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="short-max">{copy.timeGrid.shortBreakMax}</Label>
            <div className="flex items-center gap-2">
              <Input
                id="short-max"
                type="number"
                min={0}
                max={60}
                className="w-20"
                value={shortMax}
                onChange={(e) => setShortMax(Math.max(0, Math.min(60, Number(e.target.value))))}
              />
              <span className="text-fg-muted">min</span>
            </div>
            <p className="text-[13px] text-fg-subtle">{copy.timeGrid.shortBreakMaxHelp}</p>
          </div>
          <div className="flex items-start gap-3">
            <Switch id="allow-doubles" checked={allowDoubles} onCheckedChange={setAllowDoubles} />
            <div>
              <Label htmlFor="allow-doubles">{copy.timeGrid.allowDoubles}</Label>
              <p className="text-[13px] text-fg-subtle">{copy.timeGrid.allowDoublesHelp}</p>
            </div>
          </div>
        </div>
      </fieldset>
      <div>
        <Button type="submit" disabled={save.isPending || issues.length > 0}>
          {save.isPending
            ? copy.common.saving
            : mode === 'wizard'
              ? copy.setup.saveAndContinue
              : copy.common.save}
        </Button>
      </div>
    </form>
  )
}

/** A to-scale strip of the teaching day: periods, short breaks and lunch. */
export function DayPreview({ rows, shortMax }: { rows: PeriodDraft[]; shortMax: number }) {
  const parsed = rows
    .map((r) => ({ label: r.label, s: toMinutes(r.start), e: toMinutes(r.end) }))
    .filter(
      (p): p is { label: string; s: number; e: number } =>
        p.s !== null && p.e !== null && p.e > p.s,
    )
  if (parsed.length === 0) return null
  const first = parsed[0].s
  const last = parsed[parsed.length - 1].e
  const span = Math.max(1, last - first)
  const pct = (m: number) => `${((m - first) / span) * 100}%`
  return (
    <figure className="flex flex-col gap-2">
      <figcaption className="text-sm font-medium text-fg-muted">{copy.timeGrid.preview}</figcaption>
      <div
        className="relative h-16 rounded-lg bg-surface-2"
        role="img"
        aria-label={copy.timeGrid.preview}
      >
        {parsed.map((p, i) => {
          const next = parsed[i + 1]
          const gap = next ? next.s - p.e : 0
          const kind = next ? boundaryKind(gap, shortMax) : 'none'
          return (
            <div key={i}>
              <div
                className="absolute top-1.5 bottom-1.5 flex flex-col items-center justify-center rounded-md bg-primary-tint-strong text-primary-text"
                style={{ left: pct(p.s), width: `calc(${pct(p.e)} - ${pct(p.s)})` }}
              >
                <span className="text-xs font-medium">{p.label}</span>
                <span className="text-[11px] tabular">{`${Math.floor(p.s / 60)}:${String(p.s % 60).padStart(2, '0')}`}</span>
              </div>
              {kind !== 'none' && (
                <div
                  className={cn(
                    'absolute top-0 bottom-0 flex items-center justify-center',
                    kind === 'hard' && 'hatch-avoid rounded-sm',
                  )}
                  style={{ left: pct(p.e), width: `calc(${pct(next.s)} - ${pct(p.e)})` }}
                  title={kind === 'hard' ? copy.timeGrid.lunch : copy.timeGrid.breakMinutes(gap)}
                >
                  {kind === 'hard' && (
                    <span className="rounded-sm bg-surface px-1 text-[11px] text-fg-muted [writing-mode:vertical-rl] rotate-180">
                      {copy.timeGrid.lunch}
                    </span>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </figure>
  )
}
