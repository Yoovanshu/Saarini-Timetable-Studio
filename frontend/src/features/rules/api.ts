/** Rules, rule types, sync groups and generation settings for the current term. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Schemas, unwrap } from '@/lib/api'

export type Rule = Schemas['RuleOut']
export type RuleIn = Schemas['RuleIn']
export type RuleType = Schemas['RuleTypeOut']
export type SyncGroup = Schemas['SyncOut']
export type SolverSettings = Schemas['SolverSettingsOut']

function useRefresh() {
  const qc = useQueryClient()
  return () => {
    for (const k of ['rules', 'sync-groups', 'solver-settings', 'precheck', 'issues', 'options'])
      void qc.invalidateQueries({ queryKey: [k] })
  }
}

export function useRuleTypes() {
  return useQuery({
    queryKey: ['rule-types'],
    queryFn: () => unwrap(api.GET('/api/rule-types')),
    staleTime: Infinity,
  })
}

export function useRules(termId: number | undefined) {
  return useQuery({
    queryKey: ['rules', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/rules', { params: { path: { term_id: termId as number } } }),
      ),
    enabled: !!termId,
  })
}

export function useRuleMutations(termId: number | undefined) {
  const refresh = useRefresh()
  return {
    save: useMutation({
      mutationFn: (v: { id?: number; rev?: number; body: RuleIn }) =>
        v.id
          ? unwrap(
              api.PATCH('/api/rules/{rule_id}', {
                params: { path: { rule_id: v.id } },
                body: { ...v.body, rev: v.rev as number },
              }),
            )
          : unwrap(
              api.POST('/api/terms/{term_id}/rules', {
                params: { path: { term_id: termId as number } },
                body: v.body,
              }),
            ),
      onSuccess: refresh,
    }),
    remove: useMutation({
      mutationFn: (id: number) =>
        unwrap(api.DELETE('/api/rules/{rule_id}', { params: { path: { rule_id: id } } })),
      onSuccess: refresh,
    }),
  }
}

export function useSyncGroups(termId: number | undefined) {
  return useQuery({
    queryKey: ['sync-groups', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/sync-groups', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId,
  })
}

export function useSyncMutations(termId: number | undefined) {
  const refresh = useRefresh()
  return {
    save: useMutation({
      mutationFn: (v: { id?: number; rev?: number; body: Schemas['SyncIn'] }) =>
        v.id
          ? unwrap(
              api.PATCH('/api/sync-groups/{group_id}', {
                params: { path: { group_id: v.id } },
                body: { ...v.body, rev: v.rev as number },
              }),
            )
          : unwrap(
              api.POST('/api/terms/{term_id}/sync-groups', {
                params: { path: { term_id: termId as number } },
                body: v.body,
              }),
            ),
      onSuccess: refresh,
    }),
    remove: useMutation({
      mutationFn: (id: number) =>
        unwrap(api.DELETE('/api/sync-groups/{group_id}', { params: { path: { group_id: id } } })),
      onSuccess: refresh,
    }),
  }
}

export function useSolverSettings(termId: number | undefined) {
  return useQuery({
    queryKey: ['solver-settings', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/solver-settings', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId,
  })
}

export function useSaveSolverSettings(termId: number | undefined) {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (body: Schemas['SolverSettingsIn']) =>
      unwrap(
        api.PUT('/api/terms/{term_id}/solver-settings', {
          params: { path: { term_id: termId as number } },
          body,
        }),
      ),
    onSuccess: refresh,
  })
}
