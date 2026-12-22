/**
 * Pure layout helpers for the timetable grids: which grid column each period sits in (with a
 * narrow lunch band after every long break), and stacking sessions that overlap in time into
 * lanes so parallel sessions sit one above another.
 */

export type PeriodInfo = { index: number; label: string; start: string; end: string }
export type BoundaryInfo = { after: number; kind: string }

export type Columns = {
  /** grid-template-columns for the period area (no header column) */
  template: string
  /** 1-based grid column (within the period area) of each period */
  col: Map<number, number>
  /** grid columns that hold a lunch band */
  lunch: number[]
  /** periods followed by a short break (drawn as a thicker line) */
  softAfter: Set<number>
  count: number
}

export function buildColumns(
  periods: PeriodInfo[],
  boundaries: BoundaryInfo[],
  cellWidth: string,
): Columns {
  const hard = new Set(boundaries.filter((b) => b.kind === 'hard').map((b) => b.after))
  const soft = new Set(boundaries.filter((b) => b.kind === 'soft').map((b) => b.after))
  const col = new Map<number, number>()
  const parts: string[] = []
  const lunch: number[] = []
  periods.forEach((p, i) => {
    parts.push(cellWidth)
    col.set(p.index, parts.length)
    if (hard.has(p.index) && i < periods.length - 1) {
      parts.push('20px')
      lunch.push(parts.length)
    }
  })
  return { template: parts.join(' '), col, lunch, softAfter: soft, count: parts.length }
}

/** Grid column span for a session of `duration` periods starting at `start`. */
export function span(cols: Columns, start: number, duration: number): [number, number] {
  const a = cols.col.get(start) ?? 1
  const b = cols.col.get(start + duration - 1) ?? a
  return [a, b + 1]
}

export type Interval = { id: number; start: number; end: number } // end inclusive

/** Greedy interval colouring: lane per id, in start order. Returns lanes and the lane count. */
export function assignLanes(items: Interval[]): { lane: Map<number, number>; lanes: number } {
  const sorted = [...items].sort((a, b) => a.start - b.start || b.end - a.end || a.id - b.id)
  const laneEnd: number[] = []
  const lane = new Map<number, number>()
  for (const it of sorted) {
    let l = laneEnd.findIndex((end) => end < it.start)
    if (l === -1) {
      l = laneEnd.length
      laneEnd.push(it.end)
    } else laneEnd[l] = it.end
    lane.set(it.id, l)
  }
  return { lane, lanes: laneEnd.length }
}

export const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
export const DAY_SHORT = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
