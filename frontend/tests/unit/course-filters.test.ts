/** Unit tests for the Courses page's filtering, chip counts and row order. */
import {
  ALL,
  countCourses,
  filterCourses,
  inParity,
  type CourseLike,
  type View,
  matchesParts,
  resolveView,
  semesterLabel,
  semesterOf,
  sortCourses,
  typeChipLabel,
  typeChips,
} from '@/features/courses/filters'

let n = 0
function course(
  over: Partial<CourseLike> & { sem?: number | null; prog?: number | null },
): CourseLike {
  const { sem = null, prog = 1, ...rest } = over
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
    programme_hints: prog === null ? [] : [{ programme_id: prog, semester: sem }],
    ...rest,
  }
}

const view = (over: Partial<View> = {}): View => ({
  parity: 'all',
  programmeId: null,
  query: '',
  showInactive: false,
  type: ALL,
  parts: 'any',
  ...over,
})

const odd1 = course({ sem: 1, type: 'core' })
const odd3 = course({ sem: 3, type: 'elective', default_tutorial_periods: 1 })
const even2 = course({ sem: 2, type: 'core', default_practical_periods: 1 })
const even4 = course({ sem: 4, type: 'research' })
const noSem = course({ sem: null, type: 'skill' })
const off = course({ sem: 1, type: 'core', is_active: false })
const all = [odd1, odd3, even2, even4, noSem, off]

describe('odd and even semesters', () => {
  it('odd shows I and III, even shows II and IV, all shows everything', () => {
    expect(filterCourses(all, view({ parity: 'odd' }))).toEqual([odd1, odd3, noSem])
    expect(filterCourses(all, view({ parity: 'even' }))).toEqual([even2, even4, noSem])
    expect(filterCourses(all, view({ parity: 'all' }))).toHaveLength(5)
  })
  it('a course with no semester is always shown', () => {
    expect(inParity(noSem, 'odd')).toBe(true)
    expect(inParity(noSem, 'even')).toBe(true)
    expect(inParity(course({ prog: null }), 'even')).toBe(true)
  })
})

describe('parts', () => {
  it('lecture only means lectures and nothing else', () => {
    expect(matchesParts(odd1, 'lecture')).toBe(true)
    expect(matchesParts(odd3, 'lecture')).toBe(false)
    expect(matchesParts(even2, 'lecture')).toBe(false)
    expect(matchesParts(course({ default_lecture_periods: 0 }), 'lecture')).toBe(false)
  })
  it('with a tutorial or a practical', () => {
    expect(filterCourses(all, view({ parts: 'tutorial' }))).toEqual([odd3])
    expect(filterCourses(all, view({ parts: 'practical' }))).toEqual([even2])
  })
})

describe('chip counts', () => {
  it('type counts follow the semester toggle but not the type chip', () => {
    const odd = countCourses(all, view({ parity: 'odd', type: 'core' }))
    // odd view: odd1 (core), odd3 (elective), noSem (skill); the inactive course is hidden
    expect(odd.types).toEqual({ core: 1, elective: 1, skill: 1 })
    expect(odd.allTypes).toBe(3)
    const even = countCourses(all, view({ parity: 'even' }))
    expect(even.types).toEqual({ core: 1, research: 1, skill: 1 })
  })
  it('type chips come in the fixed order and only for types that are present', () => {
    const c = countCourses(all, view())
    expect(typeChips(c)).toEqual(['core', 'elective', 'skill', 'research'])
    expect(
      typeChips({ types: { mystery: 2, open_elective: 1 }, allTypes: 3, parts: c.parts }),
    ).toEqual(['open_elective', 'mystery'])
  })
  it('parts counts follow the type chip but not the parts chip', () => {
    const c = countCourses(all, view({ type: 'core', parts: 'tutorial' }))
    // active core courses: odd1 (lecture only), even2 (practical)
    expect(c.parts).toEqual({ any: 2, lecture: 1, tutorial: 0, practical: 1 })
  })
  it('the search and the programme filter narrow the counts', () => {
    const other = course({ prog: 2, sem: 1 })
    const c = countCourses([...all, other], view({ programmeId: 2 }))
    expect(c.allTypes).toBe(1)
    expect(countCourses(all, view({ query: odd3.code ?? '' })).types).toEqual({ elective: 1 })
  })
  it('switched-off courses count only when they are shown', () => {
    expect(countCourses(all, view({ showInactive: true })).types.core).toBe(3)
  })
})

describe('row order', () => {
  it('sorts by programme, then semester, then type, then code; no semester last', () => {
    const a = course({ prog: 2, sem: 1, type: 'core', code: 'B 1' })
    const b = course({ prog: 1, sem: null, type: 'core', code: 'A 0' })
    const c = course({ prog: 1, sem: 2, type: 'elective', code: 'A 3' })
    const d = course({ prog: 1, sem: 2, type: 'core', code: 'A 10' })
    const e = course({ prog: 1, sem: 2, type: 'core', code: 'A 9' })
    const f = course({ prog: 1, sem: 1, type: 'skill', code: 'A 5' })
    const g = course({ prog: null, sem: null, type: 'core', code: 'Z' })
    const code = (id: number) => (id === 1 ? 'MBA' : 'MCOM')
    const out = sortCourses([a, b, c, d, e, f, g], code).map((x) => x.code)
    expect(out).toEqual(['A 5', 'A 9', 'A 10', 'A 3', 'A 0', 'B 1', 'Z'])
  })
})

describe('a stale type chip', () => {
  it('counts the parts with the resolved type (All) when the chosen chip has vanished', () => {
    // "research" only exists in an even semester; in the odd view its chip is gone
    const r = resolveView(all, view({ parity: 'odd', type: 'research' }))
    expect(r.chips).toEqual(['core', 'elective', 'skill'])
    expect(r.view.type).toBe(ALL)
    // odd view, all types: odd1 (lecture), odd3 (tutorial), noSem (lecture)
    expect(r.counts.parts).toEqual({ any: 3, lecture: 2, tutorial: 1, practical: 0 })
    // the old behaviour counted with "research" and showed zeros while rows were listed
    expect(countCourses(all, view({ parity: 'odd', type: 'research' })).parts.any).toBe(0)
    expect(filterCourses(all, r.view)).toHaveLength(3)
  })
  it('keeps a type that still has courses', () => {
    const r = resolveView(all, view({ parity: 'odd', type: 'core' }))
    expect(r.view.type).toBe('core')
    expect(r.counts.parts.any).toBe(1)
  })
})

describe('type chip labels', () => {
  it('uses the label, the key, or "No type" for a blank one', () => {
    expect(typeChipLabel('core', { core: 'Core' }, 'No type')).toBe('Core')
    expect(typeChipLabel('mystery', {}, 'No type')).toBe('mystery')
    expect(typeChipLabel('', {}, 'No type')).toBe('No type')
    expect(typeChipLabel('x', { x: '  ' }, 'No type')).toBe('No type')
  })
})

describe('several programme hints', () => {
  const multi = (hints: { programme_id: number; semester: number | null }[]) =>
    course({ programme_hints: hints })
  const both = multi([
    { programme_id: 1, semester: 1 },
    { programme_id: 1, semester: 2 },
  ])
  const second = multi([
    { programme_id: 1, semester: null },
    { programme_id: 2, semester: 4 },
  ])
  it('shows in odd and in even when any hinted semester matches', () => {
    expect(inParity(both, 'odd')).toBe(true)
    expect(inParity(both, 'even')).toBe(true)
    expect(inParity(second, 'odd')).toBe(false)
    expect(inParity(second, 'even')).toBe(true)
  })
  it('a course with no semester in any hint always shows', () => {
    expect(inParity(multi([{ programme_id: 1, semester: null }]), 'odd')).toBe(true)
    expect(inParity(multi([]), 'even')).toBe(true)
  })
  it('the programme filter matches any hinted programme', () => {
    expect(filterCourses([both, second], view({ programmeId: 2 }))).toEqual([second])
    expect(filterCourses([both, second], view({ programmeId: 1 }))).toEqual([both, second])
  })
  it('the Sem column joins the semesters, with a dash for none', () => {
    expect(semesterLabel(both)).toBe('1/2')
    expect(semesterLabel(second)).toBe('4')
    expect(
      semesterLabel(
        multi([
          { programme_id: 1, semester: 2 },
          { programme_id: 2, semester: 2 },
        ]),
      ),
    ).toBe('2')
    expect(semesterLabel(multi([]))).toBe('—')
  })
  it('sorts by the first hint that has a semester', () => {
    expect(semesterOf(second)).toBe(4)
    const early = multi([{ programme_id: 1, semester: 3 }])
    const out = sortCourses([second, early], () => 'MBA')
    expect(out).toEqual([early, second])
  })
})

describe('programme and parity together', () => {
  const two = (): CourseLike =>
    course({
      programme_hints: [
        { programme_id: 1, semester: 2 },
        { programme_id: 2, semester: 1 },
      ],
    })

  it('needs one hint that has the programme and the parity', () => {
    const c = two()
    expect(filterCourses([c], view({ programmeId: 1, parity: 'odd' }))).toEqual([])
    expect(filterCourses([c], view({ programmeId: 2, parity: 'odd' }))).toEqual([c])
    expect(filterCourses([c], view({ programmeId: 1, parity: 'even' }))).toEqual([c])
    expect(filterCourses([c], view({ programmeId: 2, parity: 'even' }))).toEqual([])
  })

  it('lets a hint with no semester satisfy any parity', () => {
    const c = course({ programme_hints: [{ programme_id: 1, semester: null }] })
    expect(filterCourses([c], view({ programmeId: 1, parity: 'odd' }))).toEqual([c])
    expect(filterCourses([c], view({ programmeId: 1, parity: 'even' }))).toEqual([c])
  })

  it('makes the chip counts follow the same test', () => {
    const c = two()
    const other = course({ type: 'elective', prog: 1, sem: 1 })
    const odd1 = countCourses([c, other], view({ programmeId: 1, parity: 'odd' }))
    expect(odd1.allTypes).toBe(1)
    expect(odd1.types).toEqual({ elective: 1 })
    const odd2 = countCourses([c, other], view({ programmeId: 2, parity: 'odd' }))
    expect(odd2.allTypes).toBe(1)
    expect(odd2.types).toEqual({ core: 1 })
    expect(odd2.parts.any).toBe(1)
    const even1 = countCourses([c, other], view({ programmeId: 1, parity: 'even' }))
    expect(even1.types).toEqual({ core: 1 })
  })
})
