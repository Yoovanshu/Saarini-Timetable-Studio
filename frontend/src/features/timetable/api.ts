/**
 * Timetable data: versions, the term board (sessions), placements (with optimistic updates),
 * clashes and warnings, placement options, suggestions and accepted warnings.
 * Depends on: lib/api (typed client), TanStack Query.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Schemas, unwrap } from '@/lib/api'

export type Version = Schemas['VersionOut']
export type BoardSession = Schemas['BoardSession']
export type BoardCohort = Schemas['BoardCohort']
export type Placement = Schemas['PlacementOut']
export type PlacementOp = Schemas['PlacementOp']
export type Issue = Schemas['IssueOut']
export type IssuesData = Schemas['IssuesOut']
export type Options = Schemas['OptionsOut']
export type Slot = Schemas['SlotOut']
export type Suggestion = Schemas['SuggestionOut']
export type Lens = Schemas['LensOut']

export const keys = {
  versions: (termId: number | undefined) => ['versions', termId] as const,
  board: (termId: number | undefined) => ['board', termId] as const,
  placements: (versionId: number | undefined) => ['placements', versionId] as const,
  issues: (versionId: number | undefined) => ['issues', versionId] as const,
}

export function useVersions(termId: number | undefined) {
  return useQuery({
    queryKey: keys.versions(termId),
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/versions', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId,
  })
}

export function useVersionActions(termId: number | undefined) {
  const qc = useQueryClient()
  const refresh = () => void qc.invalidateQueries({ queryKey: ['versions'] })
  return {
    create: useMutation({
      mutationFn: (name: string) =>
        unwrap(
          api.POST('/api/terms/{term_id}/versions', {
            params: { path: { term_id: termId as number } },
            body: { name },
          }),
        ),
      onSuccess: refresh,
    }),
    publish: useMutation({
      mutationFn: (id: number) =>
        unwrap(
          api.POST('/api/versions/{version_id}/publish', {
            params: { path: { version_id: id } },
          }),
        ),
      onSuccess: () => {
        refresh()
        void qc.invalidateQueries({ queryKey: ['solver-latest'] })
      },
    }),
    duplicate: useMutation({
      mutationFn: (id: number) =>
        unwrap(
          api.POST('/api/versions/{version_id}/duplicate', {
            params: { path: { version_id: id } },
            body: {},
          }),
        ),
      onSuccess: refresh,
    }),
    rename: useMutation({
      mutationFn: (v: { id: number; rev: number; name: string }) =>
        unwrap(
          api.PATCH('/api/versions/{version_id}', {
            params: { path: { version_id: v.id } },
            body: { rev: v.rev, name: v.name },
          }),
        ),
      onSuccess: refresh,
    }),
    remove: useMutation({
      mutationFn: (id: number) =>
        unwrap(api.DELETE('/api/versions/{version_id}', { params: { path: { version_id: id } } })),
      onSuccess: refresh,
    }),
  }
}

export function useBoard(termId: number | undefined) {
  return useQuery({
    queryKey: keys.board(termId),
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/board', { params: { path: { term_id: termId as number } } }),
      ),
    enabled: !!termId,
  })
}

export function usePlacements(versionId: number | undefined) {
  return useQuery({
    queryKey: keys.placements(versionId),
    queryFn: () =>
      unwrap(
        api.GET('/api/versions/{version_id}/placements', {
          params: { path: { version_id: versionId as number } },
        }),
      ),
    enabled: !!versionId,
  })
}

export function useIssues(versionId: number | undefined) {
  return useQuery({
    queryKey: keys.issues(versionId),
    queryFn: () =>
      unwrap(
        api.GET('/api/versions/{version_id}/issues', {
          params: { path: { version_id: versionId as number } },
        }),
      ),
    enabled: !!versionId,
    placeholderData: (p) => p,
  })
}

/** Apply ops to the cached placements immediately, so the grid moves before the server answers. */
export function applyOpsLocally(list: Placement[], ops: PlacementOp[]): Placement[] {
  const map = new Map(list.map((p) => [p.session_id, { ...p }]))
  for (const op of ops) {
    const cur = map.get(op.session_id)
    if (op.unplace) {
      map.delete(op.session_id)
      continue
    }
    const moving = op.day != null && op.start_period != null
    if (!cur && !moving) continue
    const next: Placement = cur ?? {
      id: -op.session_id,
      rev: 0,
      session_id: op.session_id,
      day: 0,
      start_period: 1,
      hall_id: null,
      is_locked: false,
      source: 'manual',
      note: '',
    }
    if (moving) {
      next.day = op.day as number
      next.start_period = op.start_period as number
      next.hall_id = op.hall_id ?? null
    } else if (op.set_hall || op.hall_id != null) next.hall_id = op.hall_id ?? null
    if (op.is_locked != null) next.is_locked = op.is_locked
    if (op.note != null) next.note = op.note
    map.set(op.session_id, next)
  }
  return [...map.values()]
}

/** The ops that put these sessions back where they are now (for undo). */
export function inverseOps(list: Placement[], ops: PlacementOp[]): PlacementOp[] {
  const map = new Map(list.map((p) => [p.session_id, p]))
  const seen = new Set<number>()
  const out: PlacementOp[] = []
  for (const op of ops) {
    if (seen.has(op.session_id)) continue
    seen.add(op.session_id)
    const p = map.get(op.session_id)
    out.push(
      p
        ? {
            session_id: p.session_id,
            day: p.day,
            start_period: p.start_period,
            hall_id: p.hall_id,
            set_hall: true,
            is_locked: p.is_locked,
            note: p.note,
          }
        : { session_id: op.session_id, unplace: true, is_locked: false },
    )
  }
  return out
}

export function usePatchPlacements(versionId: number | undefined) {
  const qc = useQueryClient()
  return useMutation({
    // One save at a time, so each sees the revisions the previous one returned.
    scope: { id: `placements-${versionId}` },
    mutationFn: (ops: PlacementOp[]) => {
      const revs = new Map(
        (qc.getQueryData<Placement[]>(keys.placements(versionId)) ?? []).map((p) => [
          p.session_id,
          p.rev,
        ]),
      )
      const withRevs = ops.map((op) =>
        op.unplace || op.expect_rev != null
          ? op
          : { ...op, expect_rev: revs.get(op.session_id) ?? 0 },
      )
      return unwrap(
        api.PATCH('/api/versions/{version_id}/placements', {
          params: { path: { version_id: versionId as number } },
          body: { ops: withRevs },
        }),
      )
    },
    onMutate: async (ops) => {
      const key = keys.placements(versionId)
      await qc.cancelQueries({ queryKey: key })
      const before = qc.getQueryData<Placement[]>(key)
      if (before) qc.setQueryData(key, applyOpsLocally(before, ops))
      return { before }
    },
    onError: (_e, _ops, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.placements(versionId), ctx.before)
      void qc.invalidateQueries({ queryKey: keys.placements(versionId) })
    },
    onSuccess: (data) => {
      qc.setQueryData(keys.placements(versionId), data)
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: keys.issues(versionId) })
      void qc.invalidateQueries({ queryKey: ['options', versionId] })
      void qc.invalidateQueries({ queryKey: ['versions'] })
    },
  })
}

export function fetchOptions(versionId: number, sessionId: number) {
  return unwrap(
    api.GET('/api/versions/{version_id}/placement-options', {
      params: { path: { version_id: versionId }, query: { session: sessionId } },
    }),
  )
}

export function useOptions(versionId: number | undefined, sessionId: number | null) {
  return useQuery({
    queryKey: ['options', versionId, sessionId],
    queryFn: () => fetchOptions(versionId as number, sessionId as number),
    enabled: !!versionId && !!sessionId,
    staleTime: 30_000,
  })
}

export function fetchSuggestions(versionId: number, sessionId: number, limit = 8) {
  return unwrap(
    api.GET('/api/versions/{version_id}/suggestions', {
      params: { path: { version_id: versionId }, query: { session: sessionId, limit } },
    }),
  )
}

export function useSuggestions(versionId: number | undefined, sessionId: number | null) {
  return useQuery({
    queryKey: ['options', versionId, 'suggest', sessionId],
    queryFn: () => fetchSuggestions(versionId as number, sessionId as number),
    enabled: !!versionId && !!sessionId,
  })
}

export function useLenses(cohortId: number | null) {
  return useQuery({
    queryKey: ['lenses', cohortId],
    queryFn: () =>
      unwrap(
        api.GET('/api/cohorts/{cohort_id}/lenses', {
          params: { path: { cohort_id: cohortId as number } },
        }),
      ),
    enabled: !!cohortId,
  })
}

export function useAcknowledge(versionId: number | undefined) {
  const qc = useQueryClient()
  const done = () => void qc.invalidateQueries({ queryKey: keys.issues(versionId) })
  return {
    accept: useMutation({
      mutationFn: (v: { key: string; note: string }) =>
        unwrap(
          api.POST('/api/versions/{version_id}/issues/{key}/acknowledge', {
            params: { path: { version_id: versionId as number, key: v.key } },
            body: { note: v.note },
          }),
        ),
      onSuccess: done,
    }),
    undo: useMutation({
      mutationFn: (key: string) =>
        unwrap(
          api.DELETE('/api/versions/{version_id}/issues/{key}/acknowledge', {
            params: { path: { version_id: versionId as number, key } },
          }),
        ),
      onSuccess: done,
    }),
  }
}

export function useCompare(a: number | null, b: number | null) {
  return useQuery({
    queryKey: ['compare', a, b],
    queryFn: () =>
      unwrap(
        api.GET('/api/versions/compare', { params: { query: { a: a as number, b: b as number } } }),
      ),
    enabled: !!a && !!b && a !== b,
  })
}
