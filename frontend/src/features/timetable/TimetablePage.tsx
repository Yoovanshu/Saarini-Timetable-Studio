/**
 * Timetable workspace (spec 11.4): toolbar, unplaced tray, the grid for the chosen view,
 * Inspector and Clashes & warnings panel, and a status bar. Drag and drop: picking up a card
 * fetches its placement options and tints every cell; dropping on a clash asks first;
 * dropping on a taken spot offers Swap, Place both or Cancel. Keyboard: arrows move the
 * selected card, L locks, Delete removes, Ctrl/Cmd+Z undoes, Shift+Ctrl/Cmd+Z redoes,
 * Enter opens details, Escape clears the selection. Every change saves at once.
 * Depends on: dnd-kit, features/timetable/*.
 */
import {
  DndContext,
  type DragEndEvent,
  DragOverlay,
  type DragStartEvent,
  PointerSensor,
  pointerWithin,
  rectIntersection,
  type CollisionDetection,
  useSensor,
  useSensors,
} from '@dnd-kit/core'
import { useQueryClient } from '@tanstack/react-query'
import { BookOpen, CalendarRange, CircleAlert, Lock } from 'lucide-react'
import { type CSSProperties, useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { TipCard } from '@/components/common/TipCard'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

import {
  fetchOptions,
  type Options,
  type PlacementOp,
  useOptions,
  useLenses,
  useVersionActions,
} from './api'
import { TintContext, type TintFn, TTContext, useTT } from './context'
import { DayView, OverviewView, WeekView } from './Grid'
import { Inspector } from './Inspector'
import { IssuesPanel } from './IssuesPanel'
import { SessionCard } from './SessionCard'
import { useWorkspace } from './store'
import { Toolbar } from './Toolbar'
import { UnplacedTray } from './UnplacedTray'
import { useNarrow } from './useNarrow'
import { useTimetable } from './useTimetable'

const LANE_H = { s: '40px', m: '52px', l: '68px' }
const RANK = { ok: 0, warning: 1, clash: 2 } as const
type Status = keyof typeof RANK

type Pending =
  | { kind: 'clash'; ops: PlacementOp[]; count: number }
  | { kind: 'occupied'; ops: PlacementOp[]; other: string; swap: PlacementOp[] | null }

const collision: CollisionDetection = (args) => {
  const hits = pointerWithin(args)
  return hits.length ? hits : rectIntersection(args)
}

function worst(a: Status, b: Status): Status {
  return RANK[a] >= RANK[b] ? a : b
}

/** Status and reasons for putting the session at (day, start), in a hall or the best one. */
function evaluate(
  options: Options | undefined,
  day: number,
  start: number,
  hallId?: number | null,
) {
  const slot = options?.slots.find((x) => x.day === day && x.start === start)
  if (!slot) return null
  const timeReasons = slot.reasons
  if (hallId === null) {
    return { status: slot.time_status as Status, reasons: timeReasons, hall: null as number | null }
  }
  const hall = hallId === undefined ? slot.best_hall : hallId
  const h = slot.halls.find((x) => x.hall_id === hall)
  if (!h) {
    const status = hallId === undefined ? (slot.status as Status) : (slot.time_status as Status)
    return { status, reasons: timeReasons, hall: hall ?? null }
  }
  return {
    status: worst(slot.time_status as Status, h.status as Status),
    reasons: [...timeReasons, ...h.reasons],
    hall: hall ?? null,
  }
}

function Workspace() {
  const tt = useTT()
  const ws = useWorkspace()
  const qc = useQueryClient()
  const options = useOptions(tt.version?.id, ws.dragging)
  const lenses = useLenses(ws.view === 'class' ? ws.cohortId : null)
  const [pending, setPending] = useState<Pending | null>(null)
  const narrow = useNarrow()
  const [panelOpen, setPanelOpen] = useState(false)
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 5 } }))

  // Pick something to show the first time a view opens.
  useEffect(() => {
    if (ws.view === 'hall' && !ws.hallId && tt.activeHalls[0])
      ws.set({ hallId: tt.activeHalls[0].id })
    if (ws.view === 'class' && !ws.cohortId && tt.board?.cohorts[0])
      ws.set({ cohortId: tt.board.cohorts[0].id })
    if (ws.view === 'teacher' && !ws.teacherId) {
      const first = [...tt.sessions.values()].find((s) => s.teacher_ids.length)?.teacher_ids[0]
      if (first) ws.set({ teacherId: first })
    }
    if (ws.view === 'day' && !tt.days.includes(ws.day) && tt.days.length)
      ws.set({ day: tt.days[0] })
  }, [ws, tt.activeHalls, tt.board, tt.sessions, tt.days])

  const tint: TintFn = useCallback(
    (day, start, hallId) => {
      if (!ws.dragging || !options.data) return null
      const r = evaluate(options.data, day, start, hallId)
      return r ? { status: r.status, reasons: r.reasons.map((x) => x.message) } : null
    },
    [ws.dragging, options.data],
  )

  const onDragStart = (e: DragStartEvent) => {
    const id = Number(e.active.data.current?.sessionId)
    ws.set({ dragging: id, selected: id })
  }

  const onDragEnd = async (e: DragEndEvent) => {
    const id = Number(e.active.data.current?.sessionId)
    ws.set({ dragging: null })
    const over = e.over?.data.current as
      { day: number; period: number; hallId?: number | null; tray?: boolean } | undefined
    if (!over || !tt.version) return
    const s = tt.sessions.get(id)
    const current = tt.placements.get(id)
    if (!s) return
    if (over.tray) {
      if (current) tt.change([{ session_id: id, unplace: true }], copy.timetable.unplace)
      return
    }
    if (
      current &&
      current.day === over.day &&
      current.start_period === over.period &&
      (over.hallId === undefined || over.hallId === current.hall_id)
    )
      return
    let opts = options.data
    if (!opts || opts.session_id !== id) {
      try {
        opts = await qc.fetchQuery({
          queryKey: ['options', tt.version.id, id],
          queryFn: () => fetchOptions(tt.version!.id, id),
        })
      } catch (err) {
        toast.error(errorMessage(err))
        return
      }
    }
    const r = evaluate(opts, over.day, over.period, over.hallId)
    if (!r) return
    const hall = s.needs_hall ? r.hall : null
    const ops: PlacementOp[] = [
      { session_id: id, day: over.day, start_period: over.period, hall_id: hall },
    ]
    // A taken spot in a hall row: offer swap / place both / cancel.
    if (typeof over.hallId === 'number') {
      const end = over.period + s.duration - 1
      const other = tt.placementList.find((p) => {
        if (p.session_id === id || p.hall_id !== over.hallId || p.day !== over.day) return false
        const o = tt.sessions.get(p.session_id)
        return !!o && p.start_period <= end && p.start_period + o.duration - 1 >= over.period
      })
      if (other) {
        const o = tt.sessions.get(other.session_id)
        const canSwap = current && opts?.swaps.some((w) => w.session_id === other.session_id)
        setPending({
          kind: 'occupied',
          ops,
          other: o?.label ?? '',
          swap:
            canSwap && current
              ? [
                  {
                    session_id: id,
                    day: other.day,
                    start_period: other.start_period,
                    hall_id: other.hall_id,
                  },
                  {
                    session_id: other.session_id,
                    day: current.day,
                    start_period: current.start_period,
                    hall_id: current.hall_id,
                  },
                ]
              : null,
        })
        return
      }
    }
    if (r.status === 'clash') {
      setPending({
        kind: 'clash',
        ops,
        count: r.reasons.filter((x) => x.severity === 'clash').length || 1,
      })
      return
    }
    tt.change(ops, current ? copy.timetable.moved : copy.timetable.placed)
  }

  // Keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (
        t.closest(
          'input, textarea, select, [contenteditable], [role="dialog"], [role="listbox"], [role="menu"]',
        )
      )
        return
      const st = useWorkspace.getState()
      const mod = e.ctrlKey || e.metaKey
      if (mod && e.key.toLowerCase() === 'z') {
        e.preventDefault()
        if (e.shiftKey) tt.redo()
        else tt.undo()
        return
      }
      if (mod && e.key.toLowerCase() === 'y') {
        e.preventDefault()
        tt.redo()
        return
      }
      if (st.selected == null) return
      const s = tt.sessions.get(st.selected)
      const p = tt.placements.get(st.selected)
      if (!s) return
      if (e.key === 'Escape') return st.set({ selected: null })
      if (e.key === 'Enter') return st.set({ rightTab: 'inspector' })
      if (!tt.canEdit || !p) return
      if (e.key === 'l' || e.key === 'L') {
        e.preventDefault()
        tt.change([{ session_id: s.id, is_locked: !p.is_locked }], copy.timetable.lock)
        return
      }
      if (e.key === 'Delete' || e.key === 'Backspace') {
        e.preventDefault()
        if (p.is_locked) return void toast.info(copy.timetable.lockedMove)
        tt.change([{ session_id: s.id, unplace: true }], copy.timetable.unplace)
        return
      }
      if (!e.key.startsWith('Arrow')) return
      e.preventDefault()
      if (p.is_locked) return void toast.info(copy.timetable.lockedMove)
      const idx = tt.periods.map((x) => x.index)
      let { day, start_period: start, hall_id: hall } = p
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        const i = idx.indexOf(start) + (e.key === 'ArrowLeft' ? -1 : 1)
        if (i < 0 || i + s.duration - 1 >= idx.length) return
        start = idx[i]
      } else if (st.view === 'day' || st.view === 'overview') {
        const halls = tt.hallGroups.flatMap((g) => g.halls).map((h) => h.id)
        const i = halls.indexOf(hall ?? -1) + (e.key === 'ArrowUp' ? -1 : 1)
        if (i < 0 || i >= halls.length) return
        hall = halls[i]
      } else {
        const i = tt.days.indexOf(day) + (e.key === 'ArrowUp' ? -1 : 1)
        if (i < 0 || i >= tt.days.length) return
        day = tt.days[i]
      }
      tt.change(
        [{ session_id: s.id, day, start_period: start, hall_id: hall }],
        copy.timetable.moved,
      )
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [tt])

  const lensSessions = useMemo(() => {
    if (ws.view !== 'class' || ws.lens === 'all') return null
    const l = (lenses.data ?? []).find((x) => x.key === ws.lens)
    return l ? new Set(l.sessions) : null
  }, [ws.view, ws.lens, lenses.data])

  const dragged = ws.dragging != null ? tt.sessions.get(ws.dragging) : undefined
  const summary = tt.issues?.summary
  const hallName = ws.hallId ? (tt.hallById.get(ws.hallId)?.name ?? '') : ''

  let grid: React.ReactNode = null
  if (ws.view === 'day') grid = <DayView />
  else if (ws.view === 'overview') grid = <OverviewView />
  else if (ws.view === 'hall' && ws.hallId)
    grid = (
      <WeekView
        label={hallName}
        hallId={ws.hallId}
        showHall={false}
        keep={(_s, p) => p.hall_id === ws.hallId}
      />
    )
  else if (ws.view === 'class' && ws.cohortId)
    grid = (
      <WeekView
        label={tt.cohortName.get(ws.cohortId) ?? ''}
        showHall
        keep={(s) =>
          s.cohort_ids.includes(ws.cohortId as number) && (!lensSessions || lensSessions.has(s.id))
        }
      />
    )
  else if (ws.view === 'teacher' && ws.teacherId)
    grid = (
      <WeekView
        label={tt.teacherName.get(ws.teacherId) ?? ''}
        showHall
        keep={(s) => s.teacher_ids.includes(ws.teacherId as number)}
      />
    )

  return (
    <TintContext.Provider value={tint}>
      <DndContext
        sensors={sensors}
        collisionDetection={collision}
        onDragStart={onDragStart}
        onDragEnd={(e) => void onDragEnd(e)}
        onDragCancel={() => ws.set({ dragging: null })}
      >
        <div className="relative flex min-h-0 flex-1">
          <UnplacedTray />
          <div
            className="min-w-0 flex-1 overflow-auto bg-surface"
            tabIndex={0}
            role="region"
            aria-label={copy.timetable.gridRegion}
            style={{ '--lane-h': LANE_H[ws.zoom] } as CSSProperties}
            onClick={() => ws.set({ selected: null })}
          >
            {grid}
          </div>
          <aside
            aria-label={copy.timetable.inspector}
            className={cn(
              'flex w-76 shrink-0 flex-col border-l border-border bg-surface',
              'max-[1100px]:absolute max-[1100px]:inset-y-0 max-[1100px]:right-0 max-[1100px]:z-30 max-[1100px]:shadow-lift',
              narrow && !panelOpen && 'hidden',
            )}
          >
            <div role="tablist" className="flex border-b border-border">
              {(['inspector', 'issues'] as const).map((tab) => (
                <button
                  key={tab}
                  type="button"
                  role="tab"
                  aria-selected={ws.rightTab === tab}
                  onClick={() => ws.set({ rightTab: tab })}
                  className={cn(
                    'flex-1 border-b-2 px-3 py-2.5 text-[13px] font-medium',
                    ws.rightTab === tab
                      ? 'border-primary text-primary-text'
                      : 'border-transparent text-fg-muted hover:text-fg',
                  )}
                >
                  {tab === 'inspector' ? copy.timetable.inspector : copy.timetable.issues}
                  {tab === 'issues' && summary && summary.clashes > 0 && (
                    <span className="ml-1.5 rounded-full bg-clash-tint px-1.5 text-xs text-clash-text tabular">
                      {summary.clashes}
                    </span>
                  )}
                </button>
              ))}
            </div>
            <div role="tabpanel" className="min-h-0 flex-1 overflow-y-auto">
              {ws.rightTab === 'inspector' ? <Inspector /> : <IssuesPanel />}
            </div>
          </aside>
        </div>
        <DragOverlay dropAnimation={null}>
          {dragged ? (
            <SessionCard
              session={dragged}
              placement={tt.placements.get(dragged.id)}
              overlay
              className="w-36"
            />
          ) : null}
        </DragOverlay>
      </DndContext>

      <footer
        className="flex items-center gap-4 border-t border-border bg-surface px-4 py-1.5 text-xs text-fg-muted"
        role="status"
      >
        {summary && (
          <span className="tabular">
            {copy.timetable.status(
              summary.placed,
              summary.unplaced,
              summary.clashes,
              summary.warnings,
            )}
          </span>
        )}
        {summary && summary.clashes > 0 && (
          <CircleAlert className="size-3.5 text-clash-text" aria-hidden />
        )}
        {narrow && (
          <Button
            variant="ghost"
            size="xs"
            aria-expanded={panelOpen}
            onClick={() => setPanelOpen(!panelOpen)}
          >
            {panelOpen ? copy.timetable.hidePanel : copy.timetable.showPanel}
          </Button>
        )}
        <span className="ml-auto max-[1100px]:hidden">{copy.timetable.shortcutsHint}</span>
        <span className={cn(tt.saveError && 'text-clash-text')}>
          {tt.saving
            ? copy.timetable.saving
            : tt.saveError
              ? copy.timetable.saveFailed
              : copy.timetable.saved}
        </span>
      </footer>

      <Dialog open={!!pending} onOpenChange={(o) => !o && setPending(null)}>
        <DialogContent>
          {pending?.kind === 'clash' && (
            <>
              <DialogHeader>
                <DialogTitle>{copy.timetable.placeAnywayTitle}</DialogTitle>
                <DialogDescription>
                  {copy.timetable.placeAnywayBody(pending.count)}
                </DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="subtle" onClick={() => setPending(null)}>
                  {copy.common.cancel}
                </Button>
                <Button
                  variant="danger"
                  onClick={() => {
                    tt.change(pending.ops, copy.timetable.placeAnyway)
                    setPending(null)
                  }}
                >
                  {copy.timetable.placeAnyway}
                </Button>
              </DialogFooter>
            </>
          )}
          {pending?.kind === 'occupied' && (
            <>
              <DialogHeader>
                <DialogTitle>{copy.timetable.occupiedTitle}</DialogTitle>
                <DialogDescription>{copy.timetable.occupiedBody(pending.other)}</DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="subtle" onClick={() => setPending(null)}>
                  {copy.common.cancel}
                </Button>
                <Button
                  variant="destructive"
                  onClick={() => {
                    tt.change(pending.ops, copy.timetable.placeBoth)
                    setPending(null)
                  }}
                >
                  {copy.timetable.placeBoth}
                </Button>
                {pending.swap && (
                  <Button
                    onClick={() => {
                      tt.change(pending.swap!, copy.timetable.swap)
                      setPending(null)
                    }}
                  >
                    {copy.timetable.swap}
                  </Button>
                )}
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </TintContext.Provider>
  )
}

export function TimetablePage() {
  const tt = useTimetable()
  const actions = useVersionActions(tt.term?.id)
  const setVersion = useWorkspace((s) => s.setVersion)
  const clearHistory = useWorkspace((s) => s.clearHistory)
  useEffect(() => clearHistory(), [tt.version?.id, clearHistory])

  let body: React.ReactNode
  if (!tt.term || tt.versionsLoading || tt.boardLoading) body = <Loading />
  else if (tt.error) body = <ErrorState error={tt.error} />
  else if (!tt.version)
    body = (
      <EmptyState
        icon={CalendarRange}
        title={copy.timetable.noVersionTitle}
        body={copy.timetable.noVersionBody}
        action={
          <Button
            disabled={actions.create.isPending}
            onClick={() =>
              actions.create.mutate(copy.timetable.draftName(1), {
                onSuccess: (v) => tt.term && setVersion(tt.term.id, v.id),
                onError: (e) => toast.error(errorMessage(e)),
              })
            }
          >
            {copy.timetable.createDraft}
          </Button>
        }
      />
    )
  else if (!tt.sessions.size)
    body = (
      <EmptyState
        icon={BookOpen}
        title={copy.timetable.emptyBoardTitle}
        body={copy.timetable.emptyBoardBody}
        action={
          <Button asChild variant="outline">
            <Link to="/offerings">{copy.nav.offerings}</Link>
          </Button>
        }
      />
    )

  return (
    <TTContext.Provider value={tt}>
      <h1 className="sr-only">{copy.timetable.title}</h1>
      {body ? (
        <div className="rounded-xl bg-surface">{body}</div>
      ) : (
        <div
          data-print-area
          className="-mx-4 -mb-8 flex h-[calc(100dvh-80px)] flex-col overflow-hidden rounded-xl border border-border"
        >
          <Toolbar />
          <div className="border-b border-border bg-surface px-3 py-2 empty:hidden">
            <TipCard id="timetable">{copy.timetable.tip}</TipCard>
          </div>
          {tt.version && tt.version.status !== 'draft' && (
            <p className="flex items-center gap-2 border-b border-border bg-warning-tint px-4 py-1.5 text-[13px] text-warning-text">
              <Lock className="size-3.5" aria-hidden />
              {copy.timetable.readOnly}
            </p>
          )}
          <Workspace />
        </div>
      )}
    </TTContext.Provider>
  )
}
