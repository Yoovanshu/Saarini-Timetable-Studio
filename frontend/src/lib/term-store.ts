/**
 * The term the user is working in (top bar switcher). Remembered per browser.
 * Depends on: zustand, lib/storage, TanStack Query (terms list).
 */
import { useQuery } from '@tanstack/react-query'
import { create } from 'zustand'

import { api, type Schemas, unwrap } from './api'
import { safeStorage } from './storage'

const KEY = 'saarini.termId'

type TermState = { termId: number | null; setTermId: (id: number | null) => void }

export const useTermStore = create<TermState>((set) => ({
  termId: Number(safeStorage.get(KEY)) || null,
  setTermId: (id) => {
    safeStorage.set(KEY, id ? String(id) : '')
    set({ termId: id })
  },
}))

export type Term = Schemas['TermOut']

export function useTerms(enabled = true) {
  return useQuery({
    queryKey: ['terms'],
    queryFn: () => unwrap(api.GET('/api/terms')),
    enabled,
  })
}

/** The selected term, falling back to the newest one. */
export function useCurrentTerm(): { term: Term | null; terms: Term[]; isLoading: boolean } {
  const { data, isLoading } = useTerms()
  const termId = useTermStore((s) => s.termId)
  const terms = data ?? []
  const term = terms.find((t) => t.id === termId) ?? terms[0] ?? null
  return { term, terms, isLoading }
}
