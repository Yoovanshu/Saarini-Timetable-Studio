/**
 * "Show" for an issue or search result: switch the current view so the first session is on
 * screen, select it, scroll to it and flash every involved card for two seconds.
 * Depends on: features/timetable/{context,store}.
 */
import { useCallback } from 'react'

import { useTT } from './context'
import { useWorkspace } from './store'

export function useShow() {
  const tt = useTT()
  return useCallback(
    (ids: number[]) => {
      const st = useWorkspace.getState()
      const first = ids.find((id) => tt.placements.has(id)) ?? ids[0]
      const p = tt.placements.get(first)
      const s = tt.sessions.get(first)
      const patch: Partial<typeof st> = { selected: first, flash: ids, rightTab: st.rightTab }
      if (p && s) {
        if (st.view === 'day') patch.day = p.day
        if (st.view === 'hall' && p.hall_id != null) patch.hallId = p.hall_id
        if (st.view === 'class' && !s.cohort_ids.includes(st.cohortId ?? -1)) {
          patch.cohortId = s.cohort_ids[0] ?? null
          patch.lens = 'all'
        }
        if (
          st.view === 'teacher' &&
          s.teacher_ids.length &&
          !s.teacher_ids.includes(st.teacherId ?? -1)
        )
          patch.teacherId = s.teacher_ids[0]
        if (st.view === 'teacher' && !s.teacher_ids.length) patch.view = 'day'
        if (st.view === 'hall' && p.hall_id == null) {
          patch.view = 'day'
          patch.day = p.day
        }
      }
      st.set(patch)
      window.setTimeout(() => {
        document
          .querySelector(`[data-session="${first}"]`)
          ?.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' })
      }, 50)
      window.setTimeout(() => {
        if (useWorkspace.getState().flash === ids) useWorkspace.getState().set({ flash: [] })
      }, 2000)
    },
    [tt.placements, tt.sessions],
  )
}
