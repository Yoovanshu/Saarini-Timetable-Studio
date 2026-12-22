/**
 * Session card (spec 11.4): programme colour bar, course code, short name, part and batch tag,
 * teacher, students and (outside hall views) the hall. Icons for locked, fixed time, warning
 * and clash, so colour is never the only signal. Drag to move; click to select.
 * Depends on: dnd-kit, features/timetable/{context,store,cat}.
 */
import { useDraggable } from '@dnd-kit/core'
import { CircleAlert, Lock, Pin, TriangleAlert } from 'lucide-react'
import type { CSSProperties, KeyboardEvent } from 'react'

import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

import type { BoardSession, Placement } from './api'
import { CAT_BAR, CAT_TEXT, CAT_TINT, sessionColour } from './cat'
import { useTT } from './context'
import { useWorkspace } from './store'

export function SessionCard({
  session: s,
  placement,
  showHall = true,
  style,
  className,
  overlay = false,
}: {
  session: BoardSession
  placement?: Placement
  showHall?: boolean
  style?: CSSProperties
  className?: string
  overlay?: boolean
}) {
  const tt = useTT()
  const colourBy = useWorkspace((st) => st.colourBy)
  const zoom = useWorkspace((st) => st.zoom)
  const selected = useWorkspace((st) => st.selected === s.id)
  const flash = useWorkspace((st) => st.flash.includes(s.id))
  const set = useWorkspace((st) => st.set)
  const locked = !!placement?.is_locked
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `s-${s.id}`,
    data: { sessionId: s.id },
    disabled: overlay || !tt.canEdit || locked,
  })
  const sev = tt.severity.get(s.id)
  const c = sessionColour(s, colourBy)
  const teachers = s.teacher_ids.map((t) => tt.teacherShort.get(t) ?? '?').join(', ')
  const who = s.cohort_ids.map((id) => tt.cohortName.get(id) ?? '').join(', ')
  const hall = placement?.hall_id != null ? tt.hallById.get(placement.hall_id)?.name : undefined
  const cabin = !!placement && placement.hall_id == null && s.hall_optional
  const tag = s.tag + (s.batch ? ` ${s.batch}` : '')
  const dim = !tt.matches(s)
  const label = [
    s.course_code,
    s.course_name,
    tag,
    teachers || 'TBA',
    s.audience_label,
    hall,
    cabin ? copy.timetable.cabinLabel : '',
    sev === 'clash' ? 'has a clash' : sev === 'warning' ? 'has a warning' : '',
    locked ? 'locked' : '',
  ]
    .filter(Boolean)
    .join(', ')

  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      set({ selected: s.id, rightTab: 'inspector' })
    }
  }

  return (
    <div
      ref={overlay ? undefined : setNodeRef}
      {...(overlay ? {} : listeners)}
      {...(overlay ? {} : attributes)}
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-pressed={selected}
      title={label}
      data-session={s.id}
      onClick={(e) => {
        e.stopPropagation()
        set({ selected: s.id })
      }}
      onDoubleClick={() => set({ selected: s.id, rightTab: 'inspector' })}
      onKeyDown={onKey}
      style={style}
      className={cn(
        'relative flex min-w-0 flex-col overflow-hidden rounded-md py-1 pr-1.5 pl-2.5 text-left text-xs leading-tight select-none',
        CAT_TINT[c],
        CAT_TEXT[c],
        zoom === 's' ? 'min-h-9' : zoom === 'l' ? 'min-h-16' : 'min-h-12',
        tt.canEdit && !locked && 'cursor-grab active:cursor-grabbing',
        sev === 'clash' && 'ring-2 ring-clash ring-inset',
        selected && 'ring-2 ring-focus',
        flash && 'animate-pulse ring-2 ring-focus',
        isDragging && 'opacity-40',
        dim && 'opacity-30',
        overlay && 'shadow-lift',
        className,
      )}
    >
      <span className={cn('absolute inset-y-0 left-0 w-1', CAT_BAR[c])} aria-hidden />
      <span className="flex items-center gap-1">
        <span className="truncate font-semibold">{s.course_code || s.course_short}</span>
        <span className="shrink-0 rounded-sm bg-surface/70 px-1 text-[10px] font-medium">
          {tag}
        </span>
        <span className="ml-auto flex shrink-0 items-center gap-0.5">
          {s.pin && <Pin className="size-3" aria-hidden />}
          {locked && <Lock className="size-3" aria-hidden />}
          {sev === 'warning' && <TriangleAlert className="size-3 text-warning-text" aria-hidden />}
          {sev === 'clash' && <CircleAlert className="size-3.5 text-clash-text" aria-hidden />}
        </span>
      </span>
      {zoom !== 's' && s.course_code && (
        <span className="truncate opacity-90">{s.course_short}</span>
      )}
      <span className="flex min-w-0 items-center gap-1 opacity-90">
        <span className="truncate">{teachers || 'TBA'}</span>
        {zoom === 'l' && who && <span className="truncate">· {who}</span>}
        {showHall && hall && (
          <span className="ml-auto shrink-0 rounded-sm bg-surface/70 px-1 text-[10px] font-medium">
            {hall}
          </span>
        )}
        {cabin && (
          <span className="ml-auto shrink-0 rounded-sm bg-surface/70 px-1 text-[10px] font-medium">
            {copy.timetable.cabin}
          </span>
        )}
      </span>
    </div>
  )
}
