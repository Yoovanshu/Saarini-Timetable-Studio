/**
 * The weekly grids (spec 11.4): Day (rows are halls grouped by building), Hall, Class and
 * Teacher (rows are days), and Overview (rows are halls, columns every day and period).
 * Each row is a CSS grid: drop cells fill the background and cards sit in lanes on top, so
 * parallel sessions stack. While a card is dragged, every cell is tinted ok, warning or clash
 * (clash also hatched with an icon).
 * Depends on: dnd-kit, features/timetable/{context,layout,store,SessionCard}.
 */
import { useDroppable } from '@dnd-kit/core'
import { CircleAlert, TriangleAlert } from 'lucide-react'
import { Fragment, type ReactNode } from 'react'

import { SizeBadge } from '@/components/common/SizeBadge'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

import type { BoardSession, Placement } from './api'
import { CAT_BORDER, CAT_TEXT, CAT_TINT, catIndex, sessionColour } from './cat'
import { useTint, useTT } from './context'
import { assignLanes, DAY_NAMES, DAY_SHORT, span } from './layout'
import { SessionCard } from './SessionCard'
import { useWorkspace } from './store'

const MAX_LANES = 3

type Item = { s: BoardSession; p: Placement }

function DropCell({
  day,
  period,
  hallId,
  style,
  soft,
}: {
  day: number
  period: number
  hallId?: number | null
  style: React.CSSProperties
  soft: boolean
}) {
  const tt = useTT()
  const tint = useTint()
  const { setNodeRef, isOver } = useDroppable({
    id: `c-${day}-${period}-${hallId === undefined ? 'any' : (hallId ?? 'none')}`,
    data: { day, period, hallId },
    disabled: !tt.canEdit,
  })
  const t = tint(day, period, hallId)
  return (
    <div
      ref={setNodeRef}
      style={style}
      title={t ? [copy.timetable.cellHint(t.status), ...t.reasons].join('\n') : undefined}
      className={cn(
        'relative border-b border-l border-border',
        soft && 'border-r-2 border-r-border-strong',
        t?.status === 'ok' && 'bg-success-tint',
        t?.status === 'warning' && 'bg-warning-tint',
        t?.status === 'clash' && 'hatch-clash',
        isOver && 'outline-2 -outline-offset-2 outline-focus',
      )}
    >
      {t?.status === 'clash' && (
        <CircleAlert className="absolute top-1 right-1 size-3 text-clash-text" aria-hidden />
      )}
      {t?.status === 'warning' && (
        <TriangleAlert className="absolute top-1 right-1 size-3 text-warning-text" aria-hidden />
      )}
    </div>
  )
}

const HEAD_W = { day: '176px', week: '108px' }

export function HeaderRow({ head }: { head: 'day' | 'week' }) {
  const tt = useTT()
  const cols = tt.columns
  return (
    <div
      role="group"
      className="sticky top-0 z-20 grid border-b border-border-strong bg-surface"
      style={{ gridTemplateColumns: `${HEAD_W[head]} ${cols.template}` }}
    >
      <div className="sticky left-0 z-10 bg-surface" />
      {tt.periods.map((p) => (
        <div
          key={p.index}
          className="px-1.5 py-1.5 text-center"
          style={{ gridColumn: (cols.col.get(p.index) ?? 1) + 1 }}
        >
          <div className="text-xs font-medium text-ink">{p.label}</div>
          <div className="text-[11px] text-fg-subtle tabular">
            {p.start}-{p.end}
          </div>
        </div>
      ))}
      {cols.lunch.map((c) => (
        <div
          key={c}
          aria-hidden
          className="flex items-center justify-center bg-surface-3"
          style={{ gridColumn: c + 1 }}
        />
      ))}
    </div>
  )
}

/** One row of the grid: a header, drop cells and the row's sessions in lanes. */
export function GridRow({
  head,
  header,
  items,
  day,
  hallId,
  showHall,
  label,
}: {
  head: 'day' | 'week'
  header: ReactNode
  items: Item[]
  day: number
  hallId?: number | null
  showHall: boolean
  label: string
}) {
  const tt = useTT()
  const cols = tt.columns
  const { lane, lanes } = assignLanes(
    items.map(({ s, p }) => ({
      id: s.id,
      start: p.start_period,
      end: p.start_period + s.duration - 1,
    })),
  )
  const visibleLanes = Math.max(1, Math.min(lanes, MAX_LANES))
  const overflow = lanes > MAX_LANES
  const shown = items.filter(({ s }) => !overflow || (lane.get(s.id) ?? 0) < MAX_LANES - 1)
  const hidden = overflow ? items.filter(({ s }) => (lane.get(s.id) ?? 0) >= MAX_LANES - 1) : []
  const hiddenByStart = new Map<number, Item[]>()
  for (const it of hidden)
    hiddenByStart.set(it.p.start_period, [...(hiddenByStart.get(it.p.start_period) ?? []), it])
  const rows = `1 / span ${visibleLanes}`
  return (
    <div
      role="group"
      aria-label={label}
      className="grid gap-y-0.5"
      style={{
        gridTemplateColumns: `${HEAD_W[head]} ${cols.template}`,
        gridAutoRows: 'minmax(var(--lane-h), auto)',
      }}
    >
      <div
        className="sticky left-0 z-10 flex flex-col justify-center gap-0.5 border-b border-border bg-surface px-3 py-1"
        style={{ gridRow: rows, gridColumn: 1 }}
      >
        {header}
      </div>
      {tt.periods.map((p) => (
        <DropCell
          key={p.index}
          day={day}
          period={p.index}
          hallId={hallId}
          soft={cols.softAfter.has(p.index)}
          style={{ gridRow: rows, gridColumn: (cols.col.get(p.index) ?? 1) + 1 }}
        />
      ))}
      {cols.lunch.map((c) => (
        <div
          key={c}
          aria-hidden
          className="border-b border-border bg-surface-3"
          style={{ gridRow: rows, gridColumn: c + 1 }}
        />
      ))}
      {shown.map(({ s, p }) => {
        const [a, b] = span(cols, p.start_period, s.duration)
        return (
          <SessionCard
            key={s.id}
            session={s}
            placement={p}
            showHall={showHall}
            className="z-[1] m-0.5"
            style={{ gridColumn: `${a + 1} / ${b + 1}`, gridRow: (lane.get(s.id) ?? 0) + 1 }}
          />
        )
      })}
      {[...hiddenByStart].map(([start, list]) => {
        const [a] = span(cols, start, 1)
        return (
          <Popover key={start}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className="z-[1] m-0.5 rounded-md bg-surface-3 px-2 text-xs font-medium text-fg hover:bg-selected"
                style={{ gridColumn: a + 1, gridRow: MAX_LANES }}
              >
                {copy.timetable.moreSessions(list.length)}
              </button>
            </PopoverTrigger>
            <PopoverContent className="flex w-64 flex-col gap-1 p-2">
              {list.map(({ s, p }) => (
                <SessionCard key={s.id} session={s} placement={p} showHall={showHall} />
              ))}
            </PopoverContent>
          </Popover>
        )
      })}
    </div>
  )
}

function placedOn(
  tt: ReturnType<typeof useTT>,
  day: number,
  keep: (s: BoardSession, p: Placement) => boolean,
): Item[] {
  const out: Item[] = []
  for (const p of tt.placementList) {
    if (p.day !== day) continue
    const s = tt.sessions.get(p.session_id)
    if (s && keep(s, p)) out.push({ s, p })
  }
  return out
}

export function DayView() {
  const tt = useTT()
  const day = useWorkspace((st) => st.day)
  const noHall = placedOn(
    tt,
    day,
    (_s, p) => p.hall_id == null || !tt.hallById.get(p.hall_id)?.is_active,
  )
  return (
    <div role="group" data-grid aria-label={`${copy.timetable.views.day}: ${DAY_NAMES[day]}`}>
      <HeaderRow head="day" />
      {tt.hallGroups.map((g) => (
        <Fragment key={g.buildingId ?? 'other'}>
          <div
            role="group"
            className="sticky top-[49px] z-[15] border-b border-border bg-surface-2 px-3 py-1 text-xs font-medium text-fg-muted"
          >
            <span>{copy.timetable.building(g.name)}</span>
          </div>
          {g.halls.map((h) => (
            <GridRow
              key={h.id}
              head="day"
              label={h.name}
              day={day}
              hallId={h.id}
              showHall={false}
              items={placedOn(tt, day, (_s, p) => p.hall_id === h.id)}
              header={
                <>
                  <span className="truncate text-[13px] font-medium text-ink">{h.name}</span>
                  <span className="flex items-center gap-1.5 text-[11px] text-fg-muted tabular">
                    {copy.timetable.seats(h.capacity)}
                    <SizeBadge
                      rank={h.size_rank}
                      label={h.size_class_effective ?? ''}
                      className="h-4 px-1 text-[10px]"
                    />
                  </span>
                </>
              }
            />
          ))}
        </Fragment>
      ))}
      <GridRow
        head="day"
        label={copy.timetable.noHallOrCabin}
        day={day}
        hallId={null}
        showHall={false}
        items={noHall}
        header={
          <span className="text-[13px] font-medium text-fg-muted">
            {copy.timetable.noHallOrCabin}
          </span>
        }
      />
    </div>
  )
}

/** Hall, Class and Teacher views: rows are days. */
export function WeekView({
  keep,
  hallId,
  showHall,
  label,
}: {
  keep: (s: BoardSession, p: Placement) => boolean
  hallId?: number
  showHall: boolean
  label: string
}) {
  const tt = useTT()
  return (
    <div role="group" data-grid aria-label={label}>
      <HeaderRow head="week" />
      {tt.days.map((d) => (
        <GridRow
          key={d}
          head="week"
          label={DAY_NAMES[d]}
          day={d}
          hallId={hallId}
          showHall={showHall}
          items={placedOn(tt, d, keep)}
          header={<span className="text-[13px] font-medium text-ink">{DAY_NAMES[d]}</span>}
        />
      ))}
    </div>
  )
}

function OverviewCell({
  day,
  period,
  hallId,
  children,
}: {
  day: number
  period: number
  hallId: number
  children?: ReactNode
}) {
  const tt = useTT()
  const tint = useTint()
  const { setNodeRef, isOver } = useDroppable({
    id: `o-${day}-${period}-${hallId}`,
    data: { day, period, hallId },
    disabled: !tt.canEdit,
  })
  const t = tint(day, period, hallId)
  return (
    <div
      ref={setNodeRef}
      title={t ? [copy.timetable.cellHint(t.status), ...t.reasons].join('\n') : undefined}
      className={cn(
        'relative h-7 border-b border-l border-border',
        t?.status === 'ok' && 'bg-success-tint',
        t?.status === 'warning' && 'bg-warning-tint',
        t?.status === 'clash' && 'hatch-clash',
        isOver && 'outline-2 -outline-offset-2 outline-focus',
      )}
    >
      {children}
    </div>
  )
}

function MiniBlock({ s, p }: { s: BoardSession; p: Placement }) {
  const colourBy = useWorkspace((st) => st.colourBy)
  const set = useWorkspace((st) => st.set)
  const tt = useTT()
  const c = sessionColour(s, colourBy)
  const sev = tt.severity.get(s.id)
  return (
    <button
      type="button"
      title={`${s.label}, ${s.audience_label}`}
      aria-label={`${s.label}, ${s.audience_label}${sev === 'clash' ? ', has a clash' : ''}`}
      onClick={() => set({ selected: s.id, rightTab: 'inspector' })}
      className={cn(
        'absolute inset-0.5 truncate rounded-[3px] border-b-2 px-0.5 text-[10px] leading-5 font-semibold',
        CAT_TINT[catIndex(c)],
        CAT_TEXT[catIndex(c)],
        CAT_BORDER[catIndex(c)],
        sev === 'clash' && 'ring-2 ring-clash',
        !tt.matches(s) && 'opacity-30',
        p.is_locked && 'underline',
      )}
    >
      {s.course_code || s.course_short}
    </button>
  )
}

export function OverviewView() {
  const tt = useTT()
  const colourBy = useWorkspace((st) => st.colourBy)
  const at = new Map<string, Item>()
  for (const p of tt.placementList) {
    const s = tt.sessions.get(p.session_id)
    if (!s || p.hall_id == null) continue
    for (let k = 0; k < s.duration; k++)
      at.set(`${p.hall_id}-${p.day}-${p.start_period + k}`, { s, p })
  }
  const n = tt.periods.length
  const template = `140px repeat(${tt.days.length * n}, minmax(22px, 1fr))`
  return (
    <div role="group" data-grid aria-label={copy.timetable.views.overview} className="min-w-max">
      <div
        role="group"
        className="sticky top-0 z-20 grid bg-surface"
        style={{ gridTemplateColumns: template }}
      >
        <div className="sticky left-0 bg-surface" />
        {tt.days.map((d) => (
          <div
            key={d}
            className="border-b border-l border-border-strong py-1 text-center text-xs font-medium text-ink"
            style={{ gridColumn: `span ${n}` }}
          >
            {DAY_SHORT[d]}
          </div>
        ))}
      </div>
      {tt.hallGroups
        .flatMap((g) => g.halls)
        .map((h) => (
          <div key={h.id} role="group" className="grid" style={{ gridTemplateColumns: template }}>
            <div className="sticky left-0 z-10 truncate border-b border-border bg-surface px-2 text-xs leading-7 font-medium text-ink">
              {h.name}
            </div>
            {tt.days.flatMap((d) =>
              tt.periods.map((p) => {
                const it = at.get(`${h.id}-${d}-${p.index}`)
                return (
                  <OverviewCell key={`${d}-${p.index}`} day={d} period={p.index} hallId={h.id}>
                    {it && it.p.start_period === p.index && <MiniBlock s={it.s} p={it.p} />}
                    {it && it.p.start_period !== p.index && (
                      <span
                        className={cn(
                          'absolute inset-0.5 rounded-[3px] border-b-2',
                          CAT_TINT[catIndex(sessionColour(it.s, colourBy))],
                          CAT_BORDER[catIndex(sessionColour(it.s, colourBy))],
                        )}
                        aria-hidden
                      />
                    )}
                  </OverviewCell>
                )
              }),
            )}
          </div>
        ))}
    </div>
  )
}
