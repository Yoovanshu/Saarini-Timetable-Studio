/**
 * Everything the workspace needs, joined: the term board, the chosen version and its
 * placements, clashes and warnings, halls by building, teachers, the time grid as columns,
 * filters, and `change` / `undo` / `redo` (all edits go through `change`).
 * Depends on: features/timetable/{api,store,layout}, master/api, settings time grid, auth.
 */
import { useCallback, useMemo } from 'react'
import { toast } from 'sonner'

import { type Hall, useBuildings, useHalls, useTeachers } from '@/features/master/api'
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'

import {
  type BoardSession,
  inverseOps,
  type Placement,
  type PlacementOp,
  useBoard,
  useIssues,
  usePatchPlacements,
  usePlacements,
  useVersions,
} from './api'
import { buildColumns, type BoundaryInfo, type PeriodInfo } from './layout'
import { useWorkspace } from './store'

export type HallGroup = { buildingId: number | null; name: string; halls: Hall[] }

const CELL = { s: 'minmax(72px, 1fr)', m: 'minmax(104px, 1fr)', l: 'minmax(148px, 1fr)' }

export function useTimetable() {
  const { term } = useCurrentTerm()
  const ws = useWorkspace()
  const versions = useVersions(term?.id)
  const board = useBoard(term?.id)
  const tmpl = useTimeTemplate(term?.id)
  const halls = useHalls()
  const buildings = useBuildings()
  const teachers = useTeachers()

  const versionList = versions.data ?? []
  const chosen = term ? ws.versionByTerm[term.id] : undefined
  const version =
    versionList.find((v) => v.id === chosen) ??
    versionList.find((v) => v.status === 'draft') ??
    versionList[0] ??
    null
  const placementsQ = usePlacements(version?.id)
  const issuesQ = useIssues(version?.id)
  const patch = usePatchPlacements(version?.id)
  const canEdit = version?.status === 'draft' && term?.status !== 'archived'

  const sessions = useMemo(
    () => new Map((board.data?.sessions ?? []).map((s) => [s.id, s])),
    [board.data],
  )
  const placements = useMemo(
    () => new Map((placementsQ.data ?? []).map((p) => [p.session_id, p])),
    [placementsQ.data],
  )
  const severity = useMemo(() => {
    const m = new Map<number, 'clash' | 'warning'>()
    for (const i of issuesQ.data?.issues ?? []) {
      if (i.acknowledged || i.type === 'unplaced') continue
      for (const id of i.session_ids) {
        if (i.severity === 'clash') m.set(id, 'clash')
        else if (i.severity === 'warning' && m.get(id) !== 'clash') m.set(id, 'warning')
      }
    }
    return m
  }, [issuesQ.data])
  const teacherShort = useMemo(
    () =>
      new Map(
        (teachers.data ?? []).map((t) => [t.id, t.short_name || t.display_name || t.full_name]),
      ),
    [teachers.data],
  )
  const teacherName = useMemo(
    () => new Map((teachers.data ?? []).map((t) => [t.id, t.display_name || t.full_name])),
    [teachers.data],
  )
  const cohortName = useMemo(
    () => new Map((board.data?.cohorts ?? []).map((c) => [c.id, c.name])),
    [board.data],
  )
  const activeHalls = useMemo(() => (halls.data ?? []).filter((h) => h.is_active), [halls.data])
  const hallById = useMemo(() => new Map((halls.data ?? []).map((h) => [h.id, h])), [halls.data])
  const hallGroups: HallGroup[] = useMemo(() => {
    const bs = [...(buildings.data ?? [])].sort(
      (a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name),
    )
    const groups: HallGroup[] = bs.map((b) => ({ buildingId: b.id, name: b.name, halls: [] }))
    const other: HallGroup = { buildingId: null, name: '', halls: [] }
    const byId = new Map(groups.map((g) => [g.buildingId, g]))
    for (const h of [...activeHalls].sort(
      (a, b) =>
        a.sort_order - b.sort_order || a.name.localeCompare(b.name, undefined, { numeric: true }),
    ))
      (byId.get(h.building_id) ?? other).halls.push(h)
    return [...groups, other].filter((g) => g.halls.length > 0)
  }, [activeHalls, buildings.data])

  const periods = (tmpl.data?.periods ?? []) as unknown as PeriodInfo[]
  const bounds = (tmpl.data?.boundaries ?? []) as unknown as BoundaryInfo[]
  const columns = useMemo(
    () => buildColumns(periods, bounds, CELL[ws.zoom]),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [tmpl.data, ws.zoom],
  )
  const days = term?.teaching_days ?? [0, 1, 2, 3, 4]

  const search = ws.search.trim().toLowerCase()
  const matches = useCallback(
    (s: BoardSession) => {
      if (ws.programmes.length && !s.programme_ids.some((p) => ws.programmes.includes(p)))
        return false
      if (!search) return true
      const hay = [
        s.course_code,
        s.course_name,
        s.course_short,
        s.audience_label,
        ...s.teacher_ids.map((t) => teacherName.get(t) ?? ''),
      ]
        .join(' ')
        .toLowerCase()
      return hay.includes(search)
    },
    [ws.programmes, search, teacherName],
  )

  const current = useCallback((): Placement[] => placementsQ.data ?? [], [placementsQ.data])
  const change = useCallback(
    (ops: PlacementOp[], label: string, record = true) => {
      if (!canEdit || !ops.length) return
      const inverse = inverseOps(current(), ops)
      patch.mutate(ops, {
        onSuccess: () => {
          if (record) useWorkspace.getState().record({ ops, inverse, label })
        },
        onError: (e) => toast.error(errorMessage(e)),
      })
    },
    [canEdit, current, patch],
  )
  const undo = useCallback(() => {
    const st = useWorkspace.getState()
    const last = st.undo.at(-1)
    if (!last || !canEdit) return
    const redoInverse = inverseOps(current(), last.inverse)
    patch.mutate(last.inverse, {
      onSuccess: () =>
        useWorkspace.setState({
          undo: st.undo.slice(0, -1),
          redo: [...st.redo, { ops: last.inverse, inverse: redoInverse, label: last.label }],
        }),
      onError: (e) => toast.error(errorMessage(e)),
    })
  }, [canEdit, current, patch])
  const redo = useCallback(() => {
    const st = useWorkspace.getState()
    const last = st.redo.at(-1)
    if (!last || !canEdit) return
    const undoInverse = inverseOps(current(), last.inverse)
    patch.mutate(last.inverse, {
      onSuccess: () =>
        useWorkspace.setState({
          redo: st.redo.slice(0, -1),
          undo: [...st.undo, { ops: last.inverse, inverse: undoInverse, label: last.label }],
        }),
      onError: (e) => toast.error(errorMessage(e)),
    })
  }, [canEdit, current, patch])

  return {
    term,
    version,
    versions: versionList,
    versionsLoading: versions.isLoading,
    board: board.data,
    boardLoading: board.isLoading || tmpl.isLoading || halls.isLoading,
    error: board.error ?? versions.error ?? placementsQ.error,
    sessions,
    placements,
    placementList: placementsQ.data ?? [],
    issues: issuesQ.data,
    severity,
    teacherShort,
    teacherName,
    teachers: teachers.data ?? [],
    cohortName,
    hallById,
    hallGroups,
    activeHalls,
    periods,
    columns,
    days,
    canEdit,
    matches,
    change,
    undo,
    redo,
    saving: patch.isPending,
    saveError: patch.isError,
  }
}

export type TT = ReturnType<typeof useTimetable>
