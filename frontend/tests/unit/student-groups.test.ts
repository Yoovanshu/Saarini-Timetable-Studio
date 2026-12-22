import { describe, expect, it } from 'vitest'

import {
  collegesSentence,
  countsFromHeaders,
  studentGroupsUrl,
  summarySentence,
} from '@/features/imports/studentGroups'

describe('student groups', () => {
  it('builds the address with the timetable and, only when chosen, the class', () => {
    expect(studentGroupsUrl(3, 7)).toBe('/api/terms/3/student-groups?version=7')
    expect(studentGroupsUrl(3, 7, null)).toBe('/api/terms/3/student-groups?version=7')
    expect(studentGroupsUrl(3, 7, 12)).toBe('/api/terms/3/student-groups?version=7&cohort_id=12')
  })

  it('reads only counts from the reply and says them in plain words', () => {
    const h = new Headers({
      'X-Students-Matched': '420',
      'X-Students-Not-Matched': '3',
      'X-Students-With-Clash': '0',
    })
    const c = countsFromHeaders(h)
    expect(c).toMatchObject({ matched: 420, notMatched: 3, clashes: 0, unplacedStudents: 0 })
    expect(c.colleges).toEqual([])
    expect(summarySentence(c)).toContain('420 students')
    expect(summarySentence(c)).not.toContain('incomplete')
    expect(countsFromHeaders(new Headers())).toMatchObject({
      matched: 0,
      notMatched: 0,
      clashes: 0,
    })
  })

  it('warns when the timetable is not fully placed and lists every college spelling', () => {
    const colleges = encodeURIComponent(
      JSON.stringify([
        ['Department of Commerce', 400, 'doc'],
        ['Mystery College’s', 3, 'unrecognised'],
      ]),
    )
    const c = countsFromHeaders(
      new Headers({
        'X-Students-Matched': '403',
        'X-Students-Unplaced': '12',
        'X-Sessions-Unplaced': '5',
        'X-Students-Replaced': '2',
        'X-Students-Doc': '400',
        'X-Students-Other-College': '3',
        'X-Students-Unrecognised-College': '3',
        'X-Colleges': colleges,
      }),
    )
    expect(c.unplacedStudents).toBe(12)
    expect(summarySentence(c)).toContain('incomplete')
    expect(summarySentence(c)).toContain('12 students have 5 classes')
    expect(summarySentence(c)).toContain('2 rows were replaced')
    const text = collegesSentence(c)
    expect(text).toContain('400 students counted as the department')
    expect(text).toContain('Mystery College’s: 3 (unrecognised, counted as other college)')
    expect(text).toContain('Department of Commerce: 400 (department)')
  })
})
