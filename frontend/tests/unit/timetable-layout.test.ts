/** Unit test: timetable layout maths (columns with a lunch band, lanes for parallel sessions, spans). */
import { describe, expect, it } from 'vitest'

import { assignLanes, buildColumns, span } from '@/features/timetable/layout'

const periods = [1, 2, 3, 4, 5, 6].map((i) => ({
  index: i,
  label: `P${i}`,
  start: '',
  end: '',
}))

describe('buildColumns', () => {
  it('adds a lunch band after a long break and maps periods to columns', () => {
    const c = buildColumns(
      periods,
      [
        { after: 2, kind: 'soft' },
        { after: 4, kind: 'hard' },
      ],
      '1fr',
    )
    expect(c.count).toBe(7)
    expect(c.col.get(4)).toBe(4)
    expect(c.col.get(5)).toBe(6)
    expect(c.lunch).toEqual([5])
    expect(c.softAfter.has(2)).toBe(true)
    expect(span(c, 1, 2)).toEqual([1, 3])
    expect(span(c, 5, 2)).toEqual([6, 8])
  })
})

describe('assignLanes', () => {
  it('stacks overlapping sessions and reuses free lanes', () => {
    const { lane, lanes } = assignLanes([
      { id: 1, start: 1, end: 2 },
      { id: 2, start: 2, end: 2 },
      { id: 3, start: 3, end: 3 },
      { id: 4, start: 1, end: 1 },
    ])
    expect(lanes).toBe(2)
    expect(lane.get(3)).toBe(0)
    expect(lane.get(1)).not.toBe(lane.get(4))
    expect(lane.get(2)).toBe(lane.get(4))
  })
})
