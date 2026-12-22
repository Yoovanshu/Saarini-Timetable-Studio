/**
 * Subjects for a class: the course plan of one class (read it, check it, save it). One request
 * checks or saves every ticked subject; a save is one entry in Recent imports and can be undone.
 * Depends on: lib/api, TanStack Query.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Schemas, unwrap } from '@/lib/api'

export type Plan = Schemas['PlanOut']
export type PlanRow = Schemas['PlanRowOut']
export type PlanRowIn = Schemas['PlanRowIn']
export type PlanIn = Schemas['PlanIn']
export type PlanReport = Schemas['PlanPreviewOut']
export type PlanRowReport = Schemas['PlanRowReportOut']

export function usePlan(termId: number | undefined, cohortId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: ['course-plan', termId, cohortId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/course-plan', {
          params: { path: { term_id: termId as number }, query: { cohort_id: cohortId as number } },
        }),
      ),
    enabled: enabled && !!termId && !!cohortId,
    // Always read it again when the dialog opens: a subject may have been changed on the page.
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnMount: 'always',
  })
}

export function checkPlan(termId: number, body: PlanIn) {
  return unwrap(
    api.POST('/api/terms/{term_id}/course-plan/preview', {
      params: { path: { term_id: termId } },
      body,
    }),
  )
}

export function useCommitPlan(termId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: PlanIn) =>
      unwrap(
        api.POST('/api/terms/{term_id}/course-plan/commit', {
          params: { path: { term_id: termId } },
          body,
        }),
      ),
    onSuccess: () => {
      for (const k of [
        'course-plan',
        'offerings',
        'cohorts',
        'precheck',
        'class-load',
        'tutorial-groups',
        'courses',
        'lookup',
        'imports',
        'backups',
      ])
        void qc.invalidateQueries({ queryKey: [k] })
    },
  })
}
