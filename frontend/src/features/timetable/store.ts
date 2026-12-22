/**
 * Timetable workspace state: chosen version per term, view and what it shows, selection,
 * display options, and the undo/redo history for this working session.
 * Depends on: zustand, lib/storage (remembers the chosen version and view per browser).
 */
import { create } from 'zustand'

import { safeStorage } from '@/lib/storage'

import type { PlacementOp } from './api'

export type View = 'day' | 'hall' | 'class' | 'teacher' | 'overview'
export type ColourBy = 'programme' | 'course' | 'teacher'
export type Zoom = 's' | 'm' | 'l'
export type Change = { ops: PlacementOp[]; inverse: PlacementOp[]; label: string }

type State = {
  versionByTerm: Record<number, number>
  view: View
  day: number
  hallId: number | null
  cohortId: number | null
  teacherId: number | null
  lens: string
  selected: number | null
  dragging: number | null
  rightTab: 'inspector' | 'issues'
  trayOpen: boolean
  colourBy: ColourBy
  zoom: Zoom
  programmes: number[]
  search: string
  flash: number[]
  undo: Change[]
  redo: Change[]
  set: (patch: Partial<State>) => void
  setVersion: (termId: number, versionId: number) => void
  record: (c: Change) => void
  clearHistory: () => void
}

const saved = (() => {
  try {
    return JSON.parse(safeStorage.get('saarini.timetable') ?? '{}') as Partial<State>
  } catch {
    return {}
  }
})()

const PERSIST: (keyof State)[] = ['versionByTerm', 'view', 'colourBy', 'zoom', 'trayOpen']

export const useWorkspace = create<State>((set, get) => ({
  versionByTerm: saved.versionByTerm ?? {},
  view: saved.view ?? 'day',
  day: 0,
  hallId: null,
  cohortId: null,
  teacherId: null,
  lens: 'all',
  selected: null,
  dragging: null,
  rightTab: 'issues',
  trayOpen: saved.trayOpen ?? true,
  colourBy: saved.colourBy ?? 'programme',
  zoom: saved.zoom ?? 'm',
  programmes: [],
  search: '',
  flash: [],
  undo: [],
  redo: [],
  set: (patch) => {
    set(patch)
    if (PERSIST.some((k) => k in patch)) persist(get())
  },
  setVersion: (termId, versionId) => {
    set({ versionByTerm: { ...get().versionByTerm, [termId]: versionId }, undo: [], redo: [] })
    persist(get())
  },
  record: (c) => set({ undo: [...get().undo.slice(-199), c], redo: [] }),
  clearHistory: () => set({ undo: [], redo: [] }),
}))

function persist(s: State) {
  const out: Record<string, unknown> = {}
  for (const k of PERSIST) out[k] = s[k]
  safeStorage.set('saarini.timetable', JSON.stringify(out))
}
