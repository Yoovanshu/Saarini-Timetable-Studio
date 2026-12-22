/**
 * Classes (cohorts) and their students: queries and mutations, plus audience compiling and
 * class load. Any structural change refreshes classes, offerings and readiness.
 * Depends on: lib/api, lib/copy, lib/errors, TanStack Query, sonner.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { api, type Schemas, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { type Candidate, lectureGroupNotes } from './elective-offers'
import { ruleLines, skippedMessage } from './standard-setup'

export type CohortSummary = Schemas['CohortOut']
export type CohortDetail = Schemas['CohortDetail']
export type GroupSet = Schemas['GroupSetOut']
export type Audience = { any: AudienceTerm[] }
export type AudienceTerm = {
  cohort: number
  sections?: string[]
  groups?: Record<string, string[]>
  electives?: string[]
  combinations?: string[]
  tracks?: string[]
}

function useRefresh() {
  const qc = useQueryClient()
  return () => {
    for (const k of ['cohorts', 'cohort', 'offerings', 'precheck', 'class-load', 'audience'])
      void qc.invalidateQueries({ queryKey: [k] })
  }
}

export function useCohorts(termId: number | undefined) {
  return useQuery({
    queryKey: ['cohorts', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/cohorts', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId,
  })
}

export function useCohort(id: number | undefined) {
  return useQuery({
    queryKey: ['cohort', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/cohorts/{cohort_id}', { params: { path: { cohort_id: id as number } } }),
      ),
    enabled: !!id,
  })
}

export function useCreateCohort(termId: number) {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (body: Schemas['CohortIn']) =>
      unwrap(
        api.POST('/api/terms/{term_id}/cohorts', { params: { path: { term_id: termId } }, body }),
      ),
    onSuccess: refresh,
  })
}

export function useCohortMutations(id: number) {
  const refresh = useRefresh()
  const path = { params: { path: { cohort_id: id } } }
  return {
    update: useMutation({
      mutationFn: (body: Schemas['CohortUpdate']) =>
        unwrap(api.PATCH('/api/cohorts/{cohort_id}', { ...path, body })),
      onSuccess: refresh,
    }),
    remove: useMutation({
      mutationFn: () => unwrap(api.DELETE('/api/cohorts/{cohort_id}', path)),
      onSuccess: refresh,
    }),
    sections: useMutation({
      mutationFn: (body: Schemas['SectionsIn']) =>
        unwrap(api.PUT('/api/cohorts/{cohort_id}/sections', { ...path, body })),
      onSuccess: refresh,
    }),
    addGroupSet: useMutation({
      mutationFn: (body: Schemas['GroupSetIn']) =>
        unwrap(api.POST('/api/cohorts/{cohort_id}/group-sets', { ...path, body })),
      onSuccess: refresh,
    }),
    options: useMutation({
      mutationFn: (body: Schemas['OptionsIn']) =>
        unwrap(api.PUT('/api/cohorts/{cohort_id}/elective-options', { ...path, body })),
      onSuccess: refresh,
    }),
    saveCombos: useMutation({
      mutationFn: (body: Schemas['CombosIn']) =>
        unwrap(api.PUT('/api/cohorts/{cohort_id}/combinations', { ...path, body })),
      onSuccess: refresh,
    }),
    derive: useMutation({
      mutationFn: (body: Schemas['DeriveIn']) =>
        unwrap(api.POST('/api/cohorts/{cohort_id}/derive-combinations', { ...path, body })),
      onSuccess: (_, v) => v.apply && refresh(),
    }),
  }
}

export function checkCombos(id: number, rows: Schemas['ComboRow'][]) {
  return unwrap(
    api.POST('/api/cohorts/{cohort_id}/combinations/check', {
      params: { path: { cohort_id: id } },
      body: { rows },
    }),
  )
}

export function useGroupSetMutations() {
  const refresh = useRefresh()
  return {
    update: useMutation({
      mutationFn: (v: { id: number; body: Schemas['GroupSetUpdate'] }) =>
        unwrap(
          api.PATCH('/api/group-sets/{set_id}', {
            params: { path: { set_id: v.id } },
            body: v.body,
          }),
        ),
      onSuccess: refresh,
    }),
    remove: useMutation({
      mutationFn: (id: number) =>
        unwrap(api.DELETE('/api/group-sets/{set_id}', { params: { path: { set_id: id } } })),
      onSuccess: refresh,
    }),
    groups: useMutation({
      mutationFn: (v: { id: number; body: Schemas['GroupsIn'] }) =>
        unwrap(
          api.PUT('/api/group-sets/{set_id}/groups', {
            params: { path: { set_id: v.id } },
            body: v.body,
          }),
        ),
      onSuccess: refresh,
    }),
  }
}

export function useAudience(termId: number | undefined, audience: Audience | null) {
  return useQuery({
    queryKey: ['audience', termId, JSON.stringify(audience)],
    queryFn: () =>
      unwrap(
        api.POST('/api/audience/compile', {
          body: { term_id: termId as number, audience: audience as Record<string, unknown> },
        }),
      ),
    enabled: !!termId && !!audience && audience.any.length > 0,
    placeholderData: (prev) => prev,
    staleTime: 60_000,
  })
}

export function useClassLoad(termId: number | undefined) {
  return useQuery({
    queryKey: ['class-load', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/class-load', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId,
  })
}

export type StandardSetup = Schemas['StandardSetupOut']
export type StandardSetupClass = Schemas['ClassPlanOut']

/** What "Set up this term" would do. Writes nothing; asked afresh every time the dialog opens. */
export function useStandardSetupPreview(termId: number | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ['standard-setup-preview', termId],
    queryFn: () =>
      unwrap(
        api.POST('/api/terms/{term_id}/standard-setup/preview', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId && enabled,
    gcTime: 0,
    staleTime: 0,
    refetchOnWindowFocus: false,
  })
}

/** Create the classes the preview showed as new. Also refreshes everything readiness depends on. */
export function useStandardSetupCommit(termId: number | undefined) {
  const qc = useQueryClient()
  const refresh = useRefresh()
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/terms/{term_id}/standard-setup/commit', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    // The toasts live here, not in the caller's mutate callbacks, so they still show if the dialog
    // is closed (or unmounted) while the commit runs.
    onSuccess: (r) => {
      refresh()
      for (const k of ['course-plan', 'courses', 'lookup', 'tutorial-groups', 'backups', 'review'])
        void qc.invalidateQueries({ queryKey: [k] })
      toast.success(copy.classes.standardSetup.done(r.created))
      const lines = ruleLines(r.rules)
      if (lines.length > 0) toast.success(lines.join('. '), { duration: 10000 })
      if (r.skipped.length > 0) toast.warning(skippedMessage(r.skipped), { duration: 15000 })
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
}

/** The electives a class can offer this term, with what is ticked. Read afresh every time. */
export function useElectiveOffers(cohortId: number | undefined, enabled = true) {
  return useQuery({
    queryKey: ['elective-offers', cohortId],
    queryFn: () =>
      unwrap(
        api.GET('/api/cohorts/{cohort_id}/elective-offers', {
          params: { path: { cohort_id: cohortId as number } },
        }),
      ),
    enabled: !!cohortId && enabled,
    gcTime: 0,
    staleTime: 0,
    refetchOnWindowFocus: false,
  })
}

/** Save the ticks, student numbers and track numbers. Returns the new state. */
export function useSaveElectiveOffers(cohortId: number) {
  const qc = useQueryClient()
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (body: Schemas['ElectiveOffersIn']) =>
      unwrap(
        api.POST('/api/cohorts/{cohort_id}/elective-offers', {
          params: { path: { cohort_id: cohortId } },
          body,
        }),
      ),
    // The toast lives here so it still shows if the dialog is closed while the save runs.
    onSuccess: (r) => {
      refresh()
      for (const k of ['offerings', 'precheck', 'course-plan', 'cohort', 'cohorts'])
        void qc.invalidateQueries({ queryKey: [k] })
      toast.success(copy.classes.offerElectives.saved(r.candidates.filter((c) => c.offered).length))
      // The server leaves the groups of a subject that has teachers or placed classes: say so.
      for (const line of lectureGroupNotes(r.candidates as Candidate[], r.check.lines))
        toast.info(line, { duration: 8000 })
    },
  })
}
