/**
 * Unplaced tray (spec 11.4): sessions not yet in the timetable, grouped by class and sorted
 * hardest first (fewest possible slots). Each has Auto-place (best clash-free slot). Dropping
 * a placed card here removes it from the timetable.
 * Depends on: dnd-kit, features/timetable/{api,context,store,SessionCard}.
 */
import { useDroppable } from '@dnd-kit/core'
import { Inbox, PanelLeftClose, PanelLeftOpen, Wand2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

import { type BoardSession, fetchSuggestions } from './api'
import { useTT } from './context'
import { useNarrow } from './useNarrow'
import { SessionCard } from './SessionCard'
import { SplitUnplaced } from './SplitUnplaced'
import { useWorkspace } from './store'

export function UnplacedTray() {
  const tt = useTT()
  const narrow = useNarrow()
  const [overlay, setOverlay] = useState(false) // narrow windows: the tray floats over the grid
  const persisted = useWorkspace((s) => s.trayOpen)
  const open = narrow ? overlay : persisted
  const setOpen = (v: boolean) => (narrow ? setOverlay(v) : set({ trayOpen: v }))
  const set = useWorkspace((s) => s.set)
  const [busy, setBusy] = useState<number | null>(null)
  const { setNodeRef, isOver } = useDroppable({
    id: 'tray',
    data: { tray: true },
    disabled: !tt.canEdit,
  })
  const unplaced = [...tt.sessions.values()].filter((s) => !tt.placements.has(s.id))
  const groups = new Map<string, BoardSession[]>()
  for (const s of unplaced.sort((a, b) => a.valid_slots - b.valid_slots || a.id - b.id)) {
    const key = s.cohort_ids.map((c) => tt.cohortName.get(c) ?? '').join(' + ') || '—'
    groups.set(key, [...(groups.get(key) ?? []), s])
  }

  const autoPlace = async (s: BoardSession) => {
    if (!tt.version) return
    setBusy(s.id)
    try {
      const [best] = await fetchSuggestions(tt.version.id, s.id, 1)
      if (!best || best.status === 'clash') toast.info(copy.timetable.autoPlaceNone)
      else
        tt.change(
          [{ session_id: s.id, day: best.day, start_period: best.start, hall_id: best.hall_id }],
          copy.timetable.autoPlace,
        )
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  if (!open)
    return (
      <div className="flex w-12 shrink-0 flex-col items-center gap-2 border-r border-border bg-surface py-3">
        <Button
          variant="subtle"
          size="icon-sm"
          aria-label={copy.timetable.trayExpand}
          onClick={() => setOpen(true)}
        >
          <PanelLeftOpen />
        </Button>
        <span className="rounded-full bg-surface-3 px-1.5 text-xs font-medium tabular">
          {unplaced.length}
        </span>
      </div>
    )

  return (
    <aside
      ref={setNodeRef}
      aria-label={copy.timetable.tray}
      className={cn(
        'flex w-56 shrink-0 flex-col border-r border-border bg-surface',
        'max-[1100px]:absolute max-[1100px]:inset-y-0 max-[1100px]:left-0 max-[1100px]:z-30 max-[1100px]:shadow-lift',
        isOver && 'outline-2 -outline-offset-2 outline-focus',
      )}
    >
      <div className="flex items-center gap-2 border-b border-border px-3 py-2">
        <h2 className="text-sm font-medium text-ink">{copy.timetable.tray}</h2>
        <span className="rounded-full bg-surface-3 px-2 text-xs font-medium tabular">
          {unplaced.length}
        </span>
        <Button
          variant="subtle"
          size="icon-xs"
          className="ml-auto"
          aria-label={copy.timetable.trayCollapse}
          onClick={() => setOpen(false)}
        >
          <PanelLeftClose />
        </Button>
      </div>
      <div className="flex-1 overflow-y-auto p-2">
        <SplitUnplaced className="mb-3 px-1" />
        {unplaced.length === 0 ? (
          <p className="flex flex-col items-center gap-2 px-2 py-8 text-center text-[13px] text-fg-muted">
            <Inbox className="size-5" aria-hidden />
            {copy.timetable.trayEmpty}
          </p>
        ) : (
          [...groups].map(([name, list]) => (
            <section key={name} className="mb-3" aria-label={name}>
              <h3 className="px-1 pb-1 text-xs font-medium text-fg-muted">{name}</h3>
              <ul className="flex flex-col gap-1.5">
                {list.map((s) => (
                  <li key={s.id} className="flex flex-col gap-1">
                    <SessionCard session={s} />
                    <div className="flex items-center gap-1 px-1 text-[11px] text-fg-muted">
                      <span
                        className={cn(
                          'tabular',
                          s.valid_slots === 0 && 'font-medium text-clash-text',
                        )}
                      >
                        {copy.timetable.slots(s.valid_slots)}
                      </span>
                      {tt.canEdit && (
                        <Button
                          variant="ghost"
                          size="xs"
                          className="ml-auto h-6"
                          disabled={busy === s.id}
                          onClick={() => void autoPlace(s)}
                        >
                          <Wand2 />
                          {copy.timetable.autoPlace}
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))
        )}
      </div>
    </aside>
  )
}
