/** Shares the joined workspace data (useTimetable) with every grid piece. */
import { createContext, useContext } from 'react'

import type { TT } from './useTimetable'

export const TTContext = createContext<TT | null>(null)

export function useTT(): TT {
  const v = useContext(TTContext)
  if (!v) throw new Error('useTT outside TimetablePage')
  return v
}

export type Tint = { status: 'ok' | 'warning' | 'clash'; reasons: string[] }
/** While a card is dragged: the status of putting it at (day, start), optionally in a hall. */
export type TintFn = (day: number, start: number, hallId?: number | null) => Tint | null

export const TintContext = createContext<TintFn>(() => null)
export const useTint = () => useContext(TintContext)
