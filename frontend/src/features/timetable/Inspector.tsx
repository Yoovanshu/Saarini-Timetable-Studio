/**
 * Inspector (spec 11.4): what the selected session is, who attends, who teaches, and where it
 * sits. Day, period and hall pickers (an alternative to dragging; halls show free or busy),
 * lock, suggestions (best other slots), clean swaps, a note, and remove.
 * Depends on: features/timetable/{api,context,store,layout}.
 */
import { ArrowLeftRight, Lock, Pin, Sparkles, Trash2 } from 'lucide-react'
import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { useExplain } from '@/features/generate/api'
import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

import { useOptions, useSuggestions } from './api'
import { useTT } from './context'
import { DAY_NAMES } from './layout'
import { useWorkspace } from './store'

const NONE = '__none'
const STATUS_TONE: Record<string, string> = {
  ok: 'text-success-text',
  warning: 'text-warning-text',
  clash: 'text-clash-text',
}

function when(tt: ReturnType<typeof useTT>, day: number, start: number, duration: number) {
  const first = tt.periods.find((p) => p.index === start)?.label ?? `P${start}`
  const last = tt.periods.find((p) => p.index === start + duration - 1)?.label
  return `${DAY_NAMES[day]} ${first}${duration > 1 && last ? `-${last}` : ''}`
}

function NoteField({
  initial,
  disabled,
  onSave,
}: {
  initial: string
  disabled: boolean
  onSave: (note: string) => void
}) {
  const [note, setNote] = useState(initial)
  return (
    <section className="flex flex-col gap-1">
      <Label htmlFor="insp-note" className="text-xs">
        {copy.timetable.note}
      </Label>
      <Input
        id="insp-note"
        value={note}
        maxLength={240}
        disabled={disabled}
        placeholder={copy.timetable.notePlaceholder}
        onChange={(e) => setNote(e.target.value)}
        onBlur={() => note !== initial && onSave(note)}
      />
    </section>
  )
}

export function Inspector() {
  const tt = useTT()
  const id = useWorkspace((s) => s.selected)
  const set = useWorkspace((s) => s.set)
  const s = id != null ? tt.sessions.get(id) : undefined
  const p = id != null ? tt.placements.get(id) : undefined
  const options = useOptions(tt.version?.id, s ? s.id : null)
  const suggestions = useSuggestions(tt.version?.id, s ? s.id : null)
  const explanation = useExplain(tt.version?.id, s ? s.id : null, !!s && !p)

  if (!s)
    return (
      <p className="px-4 py-8 text-center text-[13px] text-fg-muted">
        {copy.timetable.selectSomething}
      </p>
    )

  const siblings = [...tt.sessions.values()].filter((x) => x.batch_id === s.batch_id)
  const slot = p
    ? options.data?.slots.find((x) => x.day === p.day && x.start === p.start_period)
    : undefined
  const locked = !!p?.is_locked
  const move = (day: number, start: number, hall: number | null) =>
    tt.change([{ session_id: s.id, day, start_period: start, hall_id: hall }], copy.timetable.moved)
  const editable = tt.canEdit && !locked

  return (
    <div className="flex flex-col gap-5 p-4">
      <header className="flex flex-col gap-1">
        <h3 className="text-base font-medium text-ink">
          {s.course_code && <span className="mr-1.5 text-fg-muted tabular">{s.course_code}</span>}
          {s.course_name}
        </h3>
        <p className="text-[13px] text-fg-muted">
          {copy.offerings.componentKinds[s.kind]}
          {s.batch && `, ${s.batch}`} · {copy.timetable.periodsWeek(s.duration)} ·{' '}
          {copy.timetable.sessionOf(s.index + 1, siblings.length)}
        </p>
        <div className="flex flex-wrap gap-1.5 pt-1">
          {s.pin && (
            <Badge variant="pinned">
              <Pin />
              {copy.timetable.pinned(when(tt, s.pin.day, s.pin.start, s.duration))}
            </Badge>
          )}
          {s.hall_lock != null && (
            <Badge variant="neutral">
              {copy.timetable.hallLocked(tt.hallById.get(s.hall_lock)?.name ?? '')}
            </Badge>
          )}
        </div>
      </header>

      <section className="flex flex-col gap-1">
        <h4 className="text-xs font-medium text-fg-muted">{copy.timetable.students}</h4>
        <p className="text-[13px] text-fg">{s.audience_label}</p>
        <p className="text-xs text-fg-muted">
          {copy.timetable.headcount(s.headcount, s.estimated)}
        </p>
      </section>

      <section className="flex flex-col gap-1">
        <h4 className="text-xs font-medium text-fg-muted">{copy.timetable.teachers}</h4>
        {s.teacher_ids.length === 0 ? (
          <p className="text-[13px] text-warning-text">{copy.timetable.tba}</p>
        ) : (
          <div className="flex flex-wrap gap-1">
            {s.teacher_ids.map((t) => (
              <Button
                key={t}
                variant="ghost"
                size="xs"
                onClick={() => set({ view: 'teacher', teacherId: t })}
              >
                {tt.teacherName.get(t) ?? '?'}
              </Button>
            ))}
          </div>
        )}
      </section>

      <section className="flex flex-col gap-3 rounded-lg bg-surface-2 p-3">
        {!p && (
          <div className="flex flex-col gap-1">
            <p className="text-[13px] font-medium text-fg">{copy.timetable.notPlaced}</p>
            {explanation.data && (
              <p className="text-[13px] text-fg-muted" aria-label={copy.generate.whyNot}>
                {explanation.data.sentence}
              </p>
            )}
          </div>
        )}
        <div className="grid grid-cols-2 gap-2">
          <div className="flex flex-col gap-1">
            <Label htmlFor="insp-day" className="text-xs">
              {copy.timetable.day}
            </Label>
            <Select
              value={p ? String(p.day) : undefined}
              disabled={!editable}
              onValueChange={(v) =>
                move(Number(v), p?.start_period ?? tt.periods[0]?.index ?? 1, p?.hall_id ?? null)
              }
            >
              <SelectTrigger id="insp-day" size="sm" className="w-full bg-surface">
                <SelectValue placeholder="—" />
              </SelectTrigger>
              <SelectContent>
                {tt.days.map((d) => (
                  <SelectItem key={d} value={String(d)}>
                    {DAY_NAMES[d]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="insp-period" className="text-xs">
              {copy.timetable.period}
            </Label>
            <Select
              value={p ? String(p.start_period) : undefined}
              disabled={!editable}
              onValueChange={(v) => move(p?.day ?? tt.days[0] ?? 0, Number(v), p?.hall_id ?? null)}
            >
              <SelectTrigger id="insp-period" size="sm" className="w-full bg-surface">
                <SelectValue placeholder="—" />
              </SelectTrigger>
              <SelectContent>
                {tt.periods.map((x) => (
                  <SelectItem key={x.index} value={String(x.index)}>
                    {x.label} ({x.start})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        {s.needs_hall && (
          <div className="flex flex-col gap-1">
            <Label htmlFor="insp-hall" className="text-xs">
              {copy.timetable.hall}
            </Label>
            <Select
              value={p?.hall_id != null ? String(p.hall_id) : NONE}
              disabled={!tt.canEdit || !p}
              onValueChange={(v) =>
                p &&
                tt.change(
                  [{ session_id: s.id, hall_id: v === NONE ? null : Number(v), set_hall: true }],
                  copy.timetable.hall,
                )
              }
            >
              <SelectTrigger id="insp-hall" size="sm" className="w-full bg-surface">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE}>
                  {s.hall_optional ? copy.timetable.cabin : copy.timetable.noHall}
                </SelectItem>
                {tt.activeHalls.map((h) => {
                  const ho = slot?.halls.find((x) => x.hall_id === h.id)
                  return (
                    <SelectItem key={h.id} value={String(h.id)}>
                      <span className="flex w-full items-center gap-2">
                        {h.name}
                        <span className="text-xs text-fg-muted tabular">
                          {copy.timetable.seats(h.capacity)}
                        </span>
                        {ho && (
                          <span className={cn('text-xs', STATUS_TONE[ho.status])}>
                            {ho.status === 'ok'
                              ? copy.timetable.hallFree
                              : (ho.reasons[0]?.message ?? copy.timetable.hallBusy)}
                          </span>
                        )}
                      </span>
                    </SelectItem>
                  )
                })}
              </SelectContent>
            </Select>
          </div>
        )}
        {p && (
          <div className="flex items-start gap-2">
            <Switch
              id="insp-lock"
              checked={locked}
              disabled={!tt.canEdit}
              onCheckedChange={(v) =>
                tt.change([{ session_id: s.id, is_locked: v }], copy.timetable.lock)
              }
            />
            <div className="flex flex-col">
              <Label htmlFor="insp-lock" className="font-normal">
                <Lock className="mr-1 inline size-3.5" aria-hidden />
                {copy.timetable.lock}
              </Label>
              <span className="text-xs text-fg-muted">{copy.timetable.lockHelp}</span>
            </div>
          </div>
        )}
      </section>

      {tt.canEdit && !locked && (
        <section className="flex flex-col gap-1.5">
          <h4 className="flex items-center gap-1.5 text-xs font-medium text-fg-muted">
            <Sparkles className="size-3.5" aria-hidden />
            {copy.timetable.suggestions}
          </h4>
          {suggestions.isLoading ? (
            <p className="text-xs text-fg-subtle">{copy.common.loading}</p>
          ) : (suggestions.data ?? []).length === 0 ? (
            <p className="text-xs text-fg-subtle">{copy.timetable.suggestionsEmpty}</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {(suggestions.data ?? []).map((x) => (
                <li key={`${x.day}-${x.start}`}>
                  <button
                    type="button"
                    onClick={() => move(x.day, x.start, x.hall_id)}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-surface-2"
                  >
                    <span
                      className={cn(
                        'size-2 rounded-full',
                        x.status === 'ok' ? 'bg-success' : 'bg-warning',
                      )}
                      aria-hidden
                    />
                    <span className="flex-1">
                      {when(tt, x.day, x.start, s.duration)}
                      {x.hall_id != null && (
                        <span className="text-fg-muted">, {tt.hallById.get(x.hall_id)?.name}</span>
                      )}
                    </span>
                    {x.reasons.length > 0 && (
                      <span
                        className="text-xs text-warning-text"
                        title={x.reasons.map((r) => r.message).join('\n')}
                      >
                        {x.reasons.length}
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {tt.canEdit && p && !locked && (
        <section className="flex flex-col gap-1.5">
          <h4 className="flex items-center gap-1.5 text-xs font-medium text-fg-muted">
            <ArrowLeftRight className="size-3.5" aria-hidden />
            {copy.timetable.swapWith}
          </h4>
          {(options.data?.swaps ?? []).length === 0 ? (
            <p className="text-xs text-fg-subtle">{copy.timetable.swapsEmpty}</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {(options.data?.swaps ?? []).map((w) => {
                const other = tt.sessions.get(w.session_id)
                return (
                  <li key={w.session_id}>
                    <button
                      type="button"
                      className="w-full rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-surface-2"
                      onClick={() =>
                        tt.change(
                          [
                            {
                              session_id: s.id,
                              day: w.day,
                              start_period: w.start,
                              hall_id: w.hall_id,
                            },
                            {
                              session_id: w.session_id,
                              day: p.day,
                              start_period: p.start_period,
                              hall_id: p.hall_id,
                            },
                          ],
                          copy.timetable.swap,
                        )
                      }
                    >
                      {other?.label}{' '}
                      <span className="text-fg-muted">
                        ({when(tt, w.day, w.start, s.duration)})
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      )}

      {p && (
        <NoteField
          key={`${s.id}-${p.note}`}
          initial={p.note}
          disabled={!tt.canEdit}
          onSave={(note) => tt.change([{ session_id: s.id, note }], copy.timetable.note)}
        />
      )}

      {tt.canEdit && p && (
        <Button
          variant="destructive"
          disabled={locked}
          onClick={() => tt.change([{ session_id: s.id, unplace: true }], copy.timetable.unplace)}
        >
          <Trash2 />
          {copy.timetable.unplace}
        </Button>
      )}
    </div>
  )
}
