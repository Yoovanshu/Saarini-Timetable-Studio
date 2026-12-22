/** Unit tests for the Courses page grouping (semester, then programme). */
import type { CourseLike } from '@/features/courses/filters'
import {
  groupCourses,
  orderProgrammes,
  semesterCourseCount,
  pruneSelection,
  semesterKey,
  programmeKey,
  semesterRoman,
  visibleCourseIds,
  yearOfSemester,
} from '@/features/courses/grouping'

let n = 0
function course(
  hints: { programme_id?: number | null; semester?: number | null }[],
  over: Partial<CourseLike> = {},
): CourseLike {
  n += 1
  return {
    id: n,
    code: `C${n}`,
    name: `Course ${n}`,
    short_name: '',
    type: 'core',
    is_active: true,
    credits: 4,
    default_lecture_periods: 3,
    default_tutorial_periods: 0,
    default_practical_periods: 0,
    programme_hints: hints,
    ...over,
  }
}

const progs = [{ id: 1 }, { id: 2 }]
const ids = (cs: CourseLike[]) => cs.map((c) => c.id)

describe('groupCourses', () => {
  it('groups by semester then programme, in order', () => {
    const a = course([{ programme_id: 2, semester: 3 }])
    const b = course([{ programme_id: 1, semester: 3 }])
    const c = course([{ programme_id: 1, semester: 1 }])
    const g = groupCourses([a, b, c], progs)
    expect(g.map((s) => s.semester)).toEqual([1, 3])
    expect(g[1].programmes.map((p) => p.programmeId)).toEqual([1, 2])
    expect(ids(g[1].programmes[0].courses)).toEqual([b.id])
    expect(ids(g[1].programmes[1].courses)).toEqual([a.id])
  })

  it('shows a course with two programme hints under both', () => {
    const x = course([
      { programme_id: 1, semester: 1 },
      { programme_id: 2, semester: 1 },
    ])
    const g = groupCourses([x], progs)
    expect(g).toHaveLength(1)
    expect(g[0].programmes.map((p) => p.programmeId)).toEqual([1, 2])
    expect(semesterCourseCount(g[0])).toBe(1)
  })

  it('shows a course once per programme and semester pair', () => {
    const x = course([
      { programme_id: 1, semester: 1 },
      { programme_id: 1, semester: 1 },
      { programme_id: 1, semester: 3 },
    ])
    const g = groupCourses([x], progs)
    expect(g.map((s) => s.semester)).toEqual([1, 3])
    expect(g.every((s) => s.programmes[0].courses.length === 1)).toBe(true)
  })

  it('puts courses with no semester in a last group', () => {
    const a = course([{ programme_id: 1, semester: null }])
    const b = course([{ programme_id: 1, semester: 2 }])
    const g = groupCourses([a, b], progs)
    expect(g.map((s) => s.semester)).toEqual([2, null])
  })

  it('puts courses with no programme last in their semester', () => {
    const a = course([{ semester: 1 }])
    const b = course([{ programme_id: 2, semester: 1 }])
    const c = course([])
    const g = groupCourses([a, b, c], progs)
    expect(g.map((s) => s.semester)).toEqual([1, null])
    expect(g[0].programmes.map((p) => p.programmeId)).toEqual([2, null])
    expect(g[1].programmes.map((p) => p.programmeId)).toEqual([null])
  })

  it('orders rows by type, then code', () => {
    const skill = course([{ programme_id: 1, semester: 1 }], { type: 'skill', code: 'A1' })
    const core2 = course([{ programme_id: 1, semester: 1 }], { type: 'core', code: 'B2' })
    const core1 = course([{ programme_id: 1, semester: 1 }], { type: 'core', code: 'B1' })
    const elective = course([{ programme_id: 1, semester: 1 }], { type: 'elective', code: 'A0' })
    const g = groupCourses([skill, core2, elective, core1], progs)
    expect(ids(g[0].programmes[0].courses)).toEqual([core1.id, core2.id, elective.id, skill.id])
  })

  it('returns no empty groups', () => {
    expect(groupCourses([], progs)).toEqual([])
    const a = course([{ programme_id: 1, semester: 1 }])
    const g = groupCourses([a], progs)
    expect(g).toHaveLength(1)
    expect(g[0].programmes).toHaveLength(1)
  })

  it('keeps only the semesters of the chosen parity', () => {
    const a = course([
      { programme_id: 1, semester: 1 },
      { programme_id: 1, semester: 2 },
    ])
    const free = course([{ programme_id: 1, semester: null }])
    expect(groupCourses([a, free], progs, 'odd').map((s) => s.semester)).toEqual([1, null])
    expect(groupCourses([a, free], progs, 'even').map((s) => s.semester)).toEqual([2, null])
  })

  it('keeps only the chosen programme', () => {
    const x = course([
      { programme_id: 1, semester: 1 },
      { programme_id: 2, semester: 1 },
    ])
    const g = groupCourses([x], progs, 'all', 2)
    expect(g[0].programmes.map((p) => p.programmeId)).toEqual([2])
  })

  it('places an unknown programme after the known ones', () => {
    const x = course([{ programme_id: 9, semester: 1 }])
    const y = course([{ programme_id: 2, semester: 1 }])
    const g = groupCourses([x, y], progs)
    expect(g[0].programmes.map((p) => p.programmeId)).toEqual([2, 9])
  })
})

describe('helpers', () => {
  it('orders programmes by sort_order then id', () => {
    const p = orderProgrammes([
      { id: 3, sort_order: 1 },
      { id: 2, sort_order: 0 },
      { id: 1, sort_order: 1 },
    ])
    expect(p.map((x) => x.id)).toEqual([2, 1, 3])
  })
  it('names semesters and years', () => {
    expect([1, 2, 3, 4].map(semesterRoman)).toEqual(['I', 'II', 'III', 'IV'])
    expect([1, 2, 3, 4].map(yearOfSemester)).toEqual([1, 1, 2, 2])
  })
})

describe('visibleCourseIds and pruneSelection', () => {
  const x = course([
    { programme_id: 1, semester: 1 },
    { programme_id: 2, semester: 1 },
  ])
  const y = course([{ programme_id: 1, semester: 1 }])
  const z = course([{ programme_id: 1, semester: 3 }])
  const groups = groupCourses([x, y, z], progs)

  it('lists every course when nothing is collapsed', () => {
    expect([...visibleCourseIds(groups, new Set())].sort()).toEqual([x.id, y.id, z.id].sort())
  })

  it('hides a course only when all its groups are collapsed', () => {
    const one = new Set([programmeKey(1, 1)])
    expect(visibleCourseIds(groups, one).has(y.id)).toBe(false)
    expect(visibleCourseIds(groups, one).has(x.id)).toBe(true) // still in programme 2
    const both = new Set([programmeKey(1, 1), programmeKey(1, 2)])
    expect(visibleCourseIds(groups, both).has(x.id)).toBe(false)
    expect(visibleCourseIds(groups, both).has(z.id)).toBe(true)
  })

  it('hides every programme group under a collapsed semester', () => {
    const v = visibleCourseIds(groups, new Set([semesterKey(1)]))
    expect([...v]).toEqual([z.id])
  })

  it('prunes ticks to visible courses', () => {
    const sel = { [x.id]: true, [y.id]: true, [z.id]: true }
    const v = visibleCourseIds(groups, new Set([programmeKey(1, 1)]))
    expect(pruneSelection(sel, v)).toEqual({ [x.id]: true, [z.id]: true })
  })
})
