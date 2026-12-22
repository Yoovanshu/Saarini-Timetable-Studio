/** Unit tests for the "As the course says" structure: it follows the course's own periods. */
import type { CohortDetail } from '@/features/classes/api'
import type { Course } from '@/features/master/api'
import { applyPreset } from '@/features/offerings/presets'

const cohort = { id: 7, sections: [], group_sets: [] } as unknown as CohortDetail
const course = (l: number | null, t: number | null, p: number | null) =>
  ({
    default_lecture_periods: l,
    default_tutorial_periods: t,
    default_practical_periods: p,
  }) as unknown as Course

const kinds = (c: Course | undefined, k: CohortDetail | undefined = cohort) =>
  applyPreset('follow_course', k, c).map((x) => x.kind)

describe('structure "as the course says"', () => {
  it('is a lecture only when the course has lecture periods only', () => {
    const [lec, ...rest] = applyPreset('follow_course', cohort, course(3, 0, 0))
    expect(rest).toEqual([])
    expect(lec.batches?.[0].periods_per_week).toBe(3)
  })
  it('adds tutorials in automatic groups when the course has tutorial periods', () => {
    const parts = applyPreset('follow_course', cohort, course(3, 1, 0))
    expect(parts.map((p) => p.kind)).toEqual(['lecture', 'tutorial'])
    expect(parts[1].auto_group).toMatchObject({ mode: 'max_size', periods: 1 })
  })
  it('adds a practical in Group A and Group B when the course has practical periods', () => {
    const parts = applyPreset('follow_course', cohort, course(3, 0, 2))
    expect(parts.map((p) => p.kind)).toEqual(['lecture', 'practical'])
    expect(parts[1].auto_group).toMatchObject({ mode: 'parts', parts: 2, periods: 2 })
  })
  it('has both when the course has tutorial and practical periods', () => {
    const parts = applyPreset('follow_course', cohort, course(2, 1, 1))
    expect(parts.map((p) => p.kind)).toEqual(['lecture', 'tutorial', 'practical'])
    expect(parts[0].batches?.[0].periods_per_week).toBe(2)
  })
  it('is a lecture only, with the usual 3 periods, for a course with no numbers', () => {
    const parts = applyPreset('follow_course', cohort, course(null, null, null))
    expect(parts.map((p) => p.kind)).toEqual(['lecture'])
    expect(parts[0].batches?.[0].periods_per_week).toBe(3)
    expect(kinds(undefined)).toEqual(['lecture'])
  })
  it('has no lecture when the course has 0 lecture periods but a practical or tutorial', () => {
    expect(kinds(course(0, 0, 2))).toEqual(['practical'])
    expect(kinds(course(0, 1, 1))).toEqual(['tutorial', 'practical'])
  })
  it('keeps a lecture when every number is 0, so the subject is not empty', () => {
    expect(kinds(course(0, 0, 0))).toEqual(['lecture'])
  })
  it('does not need the class to have loaded', () => {
    expect(kinds(course(3, 1, 1), undefined)).toEqual(['lecture', 'tutorial', 'practical'])
  })
})
