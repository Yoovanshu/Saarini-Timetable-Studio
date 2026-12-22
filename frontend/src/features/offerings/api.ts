/** Who teaches what: offerings, live preview, readiness and demo data. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Schemas, unwrap } from '@/lib/api'

export type Offering = Schemas['OfferingOut']
export type OfferingIn = Schemas['OfferingIn']
export type ComponentIn = Schemas['ComponentIn']
export type BatchIn = Schemas['BatchIn']

function useRefresh() {
  const qc = useQueryClient()
  return () => {
    for (const k of ['offerings', 'precheck', 'class-load', 'cohorts', 'course-plan'])
      void qc.invalidateQueries({ queryKey: [k] })
  }
}

export function useOfferings(termId: number | undefined, cohortId?: number) {
  return useQuery({
    queryKey: ['offerings', termId, cohortId ?? 'all'],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/offerings', {
          params: { path: { term_id: termId as number }, query: { cohort_id: cohortId ?? null } },
        }),
      ),
    enabled: !!termId,
  })
}

export function useSaveOffering(termId: number) {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (v: { id?: number; rev?: number; body: OfferingIn }) =>
      v.id
        ? unwrap(
            api.PUT('/api/offerings/{offering_id}', {
              params: { path: { offering_id: v.id } },
              body: { ...v.body, rev: v.rev as number },
            }),
          )
        : unwrap(
            api.POST('/api/terms/{term_id}/offerings', {
              params: { path: { term_id: termId } },
              body: v.body,
            }),
          ),
    onSuccess: refresh,
  })
}

export function useDeleteOffering() {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE('/api/offerings/{offering_id}', { params: { path: { offering_id: id } } })),
    onSuccess: refresh,
  })
}

export function previewOffering(termId: number, body: OfferingIn) {
  return unwrap(
    api.POST('/api/terms/{term_id}/offerings/preview', {
      params: { path: { term_id: termId } },
      body,
    }),
  )
}

export function usePrecheck(termId: number | undefined) {
  return useQuery({
    queryKey: ['precheck', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/precheck', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId,
  })
}

export function useDemoStatus() {
  return useQuery({ queryKey: ['demo'], queryFn: () => unwrap(api.GET('/api/demo')) })
}

export function useDemoActions() {
  const qc = useQueryClient()
  const all = () => void qc.invalidateQueries()
  return {
    load: useMutation({
      mutationFn: (body: { term_id: number; scale: 'tiny' | 'small' | 'dept' }) =>
        unwrap(api.POST('/api/demo/load', { body })),
      onSuccess: all,
    }),
    remove: useMutation({
      mutationFn: (termId: number) =>
        unwrap(api.DELETE('/api/demo/{term_id}', { params: { path: { term_id: termId } } })),
      onSuccess: all,
    }),
  }
}
