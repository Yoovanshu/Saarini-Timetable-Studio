/** Term and time-grid queries and mutations. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Schemas, unwrap } from '@/lib/api'
import { useTermStore } from '@/lib/term-store'

export type TermCreate = Schemas['TermCreate']
export type TermUpdate = Schemas['TermUpdate']
export type TimeTemplate = Schemas['TimeTemplateOut']
export type TimeTemplateIn = Schemas['TimeTemplateIn']

export function useTermSuggestion() {
  return useQuery({
    queryKey: ['term-suggest'],
    queryFn: () => unwrap(api.GET('/api/terms/suggest')),
  })
}

export function useCreateTerm() {
  const qc = useQueryClient()
  const setTermId = useTermStore((s) => s.setTermId)
  return useMutation({
    mutationFn: (body: TermCreate) => unwrap(api.POST('/api/terms', { body })),
    onSuccess: (term) => {
      setTermId(term.id)
      void qc.invalidateQueries({ queryKey: ['terms'] })
    },
  })
}

export function useUpdateTerm(termId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: TermUpdate) =>
      unwrap(api.PATCH('/api/terms/{term_id}', { params: { path: { term_id: termId } }, body })),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['terms'] }),
  })
}

export function useTimeTemplate(termId: number | undefined) {
  return useQuery({
    queryKey: ['time-template', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/time-template', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId,
  })
}

export function useSaveTimeTemplate(termId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: TimeTemplateIn) =>
      unwrap(
        api.PUT('/api/terms/{term_id}/time-template', {
          params: { path: { term_id: termId } },
          body,
        }),
      ),
    onSuccess: (data) => qc.setQueryData(['time-template', termId], data),
  })
}

export type CloneBody = Schemas['CloneIn']

export function useCloneTerm() {
  const qc = useQueryClient()
  const setTermId = useTermStore((s) => s.setTermId)
  return useMutation({
    mutationFn: (v: { sourceId: number; body: CloneBody }) =>
      unwrap(
        api.POST('/api/terms/{term_id}/clone', {
          params: { path: { term_id: v.sourceId } },
          body: v.body,
        }),
      ),
    onSuccess: (out) => {
      setTermId(out.term.id)
      void qc.invalidateQueries()
    },
  })
}

export function useTermStatus() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { id: number; rev: number; status: 'planning' | 'active' | 'archived' }) =>
      unwrap(
        api.POST('/api/terms/{term_id}/status', {
          params: { path: { term_id: v.id } },
          body: { rev: v.rev, status: v.status },
        }),
      ),
    onSuccess: () => void qc.invalidateQueries(),
  })
}
