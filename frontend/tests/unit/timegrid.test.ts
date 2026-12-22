/** Unit test: time-grid helpers (parse and format times, flag bad, reversed or overlapping periods). */
import { boundaryKind, checkPeriods, fmtTime, toMinutes } from '@/lib/timegrid'

describe('time grid helpers', () => {
  it('parses and formats times', () => {
    expect(toMinutes('08:25')).toBe(505)
    expect(toMinutes('8:25')).toBe(505)
    expect(toMinutes('25:00')).toBeNull()
    expect(fmtTime(505)).toBe('08:25')
    expect(fmtTime(815, '12h')).toBe('1:35 pm')
  })
  it('flags bad, reversed and overlapping periods', () => {
    const issues = checkPeriods([
      { label: 'P1', start: '09:00', end: '08:00' },
      { label: 'P2', start: 'x', end: '10:00' },
      { label: 'P3', start: '09:30', end: '10:30' },
    ])
    expect(issues.map((i) => `${i.row}:${i.kind}`)).toEqual(['0:order', '1:invalid', '2:overlap'])
  })
  it('classifies breaks', () => {
    expect(boundaryKind(0, 10)).toBe('none')
    expect(boundaryKind(10, 10)).toBe('soft')
    expect(boundaryKind(30, 10)).toBe('hard')
  })
})

import { parsePasted } from '@/features/imports/api'

describe('pasting from Excel', () => {
  it('splits tab-separated lines and drops blank lines', () => {
    expect(parsePasted('Name\tSeats\r\nHall 1\t40\n\nHall 2\t 60 \n')).toEqual([
      ['Name', 'Seats'],
      ['Hall 1', '40'],
      ['Hall 2', '60'],
    ])
  })
})
