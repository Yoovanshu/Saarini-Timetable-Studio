/**
 * Automatic tutorial and practical groups: see them, build or rebuild them, split the ones that
 * could not be placed, and split one big lecture into groups. Groups belong to the term, so a
 * rebuild refreshes offerings, readiness and the timetable.
 * Depends on: lib/api, TanStack Query.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Schemas, unwrap } from '@/lib/api'

export type GroupsOut = Schemas['GroupsOut']
export type ComponentGroups = Schemas['ComponentRow']
export type GroupsReport = Schemas['GroupsSyncOut']

function useRefresh() {
  const qc = useQueryClient()
  return () => {
    for (const k of [
      'tutorial-groups',
      'offerings',
      'precheck',
      'class-load',
      'cohorts',
      'board',
      'placements',
      'issues',
    ])
      void qc.invalidateQueries({ queryKey: [k] })
  }
}

export function useTutorialGroups(termId: number | undefined, enabled = true) {
  return useQuery({
    queryKey: ['tutorial-groups', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/tutorial-groups', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId && enabled,
  })
}

export function useBuildGroups(termId: number | undefined) {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (rebuild: boolean) =>
      unwrap(
        api.POST('/api/terms/{term_id}/tutorial-groups/sync', {
          params: { path: { term_id: termId as number } },
          body: { rebuild },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useSplitUnplaced(versionId: number | undefined) {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/versions/{version_id}/tutorial-groups/split-unplaced', {
          params: { path: { version_id: versionId as number } },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useRegroup(versionId: number | undefined) {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/versions/{version_id}/tutorial-groups/regroup', {
          params: { path: { version_id: versionId as number } },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useSplitLecture() {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (v: { offeringId: number; componentId: number; parts: number }) =>
      unwrap(
        api.POST('/api/offerings/{offering_id}/components/{component_id}/split-lecture', {
          params: { path: { offering_id: v.offeringId, component_id: v.componentId } },
          body: { parts: v.parts },
        }),
      ),
    onSuccess: refresh,
  })
}
