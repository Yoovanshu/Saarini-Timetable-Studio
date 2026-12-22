/** Unit tests for the rows of "Add subjects for a class": which rows are sent and what each sends. */
import type { PlanRow } from '@/features/offerings/plan-api'
import type { Course } from '@/features/master/api'
import {
  commonGroups,
  DEFAULT_GROUPS,
  existingChanged,
  groupsOf,
  groupsOptions,
  isCount,
  isDirty,
  joinNames,
  localErrors,
  type Row,
  rowsToSend,
  setNewRowsGroups,
  toCount,
  toRowIn,
} from '@/features/offerings/plan-rows'

const plan = (over: Partial<PlanRow>): PlanRow =>
  ({
    row_id: 'r',
    state: 'existing',
    offering_id: 5,
    course_id: 9,
    code: 'C 1',
    name: 'Demo',
    class_ids: [1],
    who: 'All',
    lecture_groups: ['Section A', 'Section B'],
    lecture_periods: 3,
    block_pattern: '2+1',
    tutorial_periods: null,
    practical_periods: null,
    practical_groups: null,
    notes: 'keep me',
    resolved: {
      lecture_periods: 3,
      tutorial_periods: 1,
      practical_periods: 0,
      practical_groups: 2,
      student_periods: 4,
    },
    manual_reason: '',
    group_problems: [],
    fingerprint: 'abc123',
    ...over,
  }) as PlanRow

const row = (state: Row['state'], over: Partial<Row> = {}, p: Partial<PlanRow> = {}): Row => ({
  key: state,
  state,
  plan: plan({ state, ...p }),
  ticked: state === 'existing' || state === 'manual',
  courseId: 9,
  who: 'All',
  edits: {},
  ...over,
})

describe('period numbers', () => {
  it('blank is null, whole numbers up to 20 count, the rest is not a number', () => {
    expect(toCount('')).toBeNull()
    expect(toCount(' 0 ')).toBe(0)
    expect(toCount('20')).toBe(20)
    expect(toCount('21')).toBeNaN()
    expect(toCount('abc')).toBeNaN()
    expect(toCount('2.5')).toBeNaN()
    expect(isCount('')).toBe(true)
    expect(isCount('x')).toBe(false)
  })
})

describe('existing subjects', () => {
  it('are not sent when untouched, or when a blank or the same number is typed', () => {
    expect(rowsToSend([row('existing')])).toEqual([])
    expect(rowsToSend([row('existing', { edits: { lecture: '3' } })])).toEqual([])
    expect(rowsToSend([row('existing', { edits: { lecture: '' } })])).toEqual([])
  })
  it('are sent with offering id and fingerprint when a period changed; others stay null (keep)', () => {
    const r = row('existing', { edits: { practical: '2' } })
    expect(existingChanged(r)).toBe(true)
    expect(rowsToSend([r])).toEqual([r])
    const out = toRowIn(r)
    expect(out).toMatchObject({
      offering_id: 5,
      fingerprint: 'abc123',
      lecture_periods: null,
      tutorial_periods: null,
      practical_periods: 2,
      lecture_groups: ['Section A', 'Section B'],
      who: 'All',
      notes: 'keep me',
    })
  })
  it('send 0 when the user types 0 (none)', () => {
    expect(toRowIn(row('existing', { edits: { tutorial: '0' } })).tutorial_periods).toBe(0)
  })
  it('never send a changed Who attends: it cannot be edited', () => {
    const out = toRowIn(row('existing', { who: 'Section A', edits: { lecture: '4' } }))
    expect(out.who).toBe('All')
    expect(out.lecture_groups).toEqual(['Section A', 'Section B'])
  })
  it('manual rows are never sent', () => {
    expect(rowsToSend([row('manual', { edits: { lecture: '9' } })])).toEqual([])
  })
})

describe('suggested subjects', () => {
  const s = (over: Partial<Row> = {}) =>
    row(
      'suggested',
      { ticked: true, ...over },
      { offering_id: null, fingerprint: '', lecture_periods: null },
    )
  it('are sent only when ticked, and carry no offering id', () => {
    expect(rowsToSend([s({ ticked: false })])).toEqual([])
    const out = toRowIn(s())
    expect(out.offering_id).toBeUndefined()
    expect(out.lecture_groups).toEqual(['Section A', 'Section B'])
  })
  it('keep the drafted groups when Who is as drafted, and drop them when it is changed', () => {
    expect(toRowIn(s()).lecture_groups).toEqual(['Section A', 'Section B'])
    expect(toRowIn(s({ who: 'Section A' })).lecture_groups).toEqual([])
  })
  it('send null for a blank box, the number typed, and 0 as 0', () => {
    expect(toRowIn(s()).lecture_periods).toBeNull()
    const out = toRowIn(s({ edits: { lecture: '', tutorial: '0', practical: '2' } }))
    expect(out.lecture_periods).toBeNull()
    expect(out.tutorial_periods).toBe(0)
    expect(out.practical_periods).toBe(2)
  })
})

describe('new course rows', () => {
  const n = (name: string, lecture = '3'): Row => ({
    key: 'new0',
    state: 'new',
    ticked: true,
    courseId: null,
    who: 'All',
    edits: {},
    fresh: { name, code: ' ', type: '', nums: { lecture, tutorial: '', practical: '1' } },
  })
  it('trim the name, drop a blank code and send blank numbers as null', () => {
    expect(toRowIn(n(' Lab '))).toEqual({
      new_course: {
        name: 'Lab',
        code: null,
        type: '',
        lecture_periods: 3,
        tutorial_periods: null,
        practical_periods: 1,
      },
      who: 'All',
      practical_groups: 2,
    })
  })
  it('need a name once a check was asked for', () => {
    expect(localErrors([n('')], new Map(), false)).toEqual({})
    expect(localErrors([n('')], new Map(), true).new0.name).toBeTruthy()
    expect(localErrors([n('Lab')], new Map(), true)).toEqual({})
  })
  it('flag a period box that is not a whole number from 0 to 20, and clear it when fixed', () => {
    expect(localErrors([n('Lab', '25')], new Map(), false).new0.periods.lecture).toBeTruthy()
    expect(localErrors([n('Lab', 'abc')], new Map(), false).new0.periods.lecture).toBeTruthy()
    expect(localErrors([n('Lab', '20')], new Map(), false)).toEqual({})
  })
})

describe('unsaved edits', () => {
  it('are noticed for changed numbers, ticks, who and added rows, not for untouched rows', () => {
    const start = [row('existing'), row('suggested', { ticked: false })]
    expect(isDirty(start, start)).toBe(false)
    expect(isDirty([row('existing', { edits: { lecture: '4' } }), start[1]], start)).toBe(true)
    expect(isDirty([start[0], { ...start[1], ticked: true }], start)).toBe(true)
    expect(isDirty([start[0], { ...start[1], who: 'Section A' }], start)).toBe(true)
    expect(isDirty([...start, row('added')], start)).toBe(true)
  })
})

describe('joinNames', () => {
  it('reads as plain words', () => {
    expect(joinNames(['A'])).toBe('A')
    expect(joinNames(['A', 'B'])).toBe('A and B')
    expect(joinNames(['A', 'B', 'C'])).toBe('A, B and C')
  })
})

describe('practical groups', () => {
  const resolvedWith = (n: number) => ({ ...plan({}).resolved, practical_periods: n })
  const withPractical = { practical_periods: 2, resolved: resolvedWith(2) }
  it('a new subject defaults to two groups, a stored number is kept', () => {
    expect(DEFAULT_GROUPS).toBe(2)
    expect(groupsOf(row('suggested'))).toBe(2)
    expect(groupsOf(row('suggested', {}, { practical_groups: 1 }))).toBe(1)
    expect(groupsOf(row('added', { groups: 1 }, { practical_groups: 4 }))).toBe(1)
  })
  it('an existing subject shows what it has now, never a chosen value', () => {
    expect(groupsOf(row('existing', {}, { practical_groups: 3 }))).toBe(3)
    expect(groupsOf(row('existing'))).toBe(2) // falls back to the resolved number
  })
  it('maps 2 and 1 to the two choices and any other number to an extra option', () => {
    expect(groupsOptions(2).map((o) => o.value)).toEqual(['2', '1'])
    expect(groupsOptions(1).map((o) => o.value)).toEqual(['2', '1'])
    const odd = groupsOptions(4)
    expect(odd.map((o) => o.value)).toEqual(['2', '1', '4'])
    expect(odd[2].label).toBe('4 groups')
    expect(groupsOptions(2)[0].label).toBe('Two groups (A and B)')
    expect(groupsOptions(2)[1].label).toBe('One group (whole class)')
  })
  it('a new row sends its groups; a new course too', () => {
    expect(toRowIn(row('suggested')).practical_groups).toBe(2)
    expect(toRowIn(row('suggested', { groups: 1 })).practical_groups).toBe(1)
    const fresh = row('new', {
      courseId: null,
      groups: 1,
      fresh: { name: 'X', code: '', type: '', nums: { lecture: '', tutorial: '', practical: '4' } },
    })
    expect(toRowIn(fresh).practical_groups).toBe(1)
  })
  it('an existing row still sends its own groups and only changed rows are sent', () => {
    const e = row('existing', { edits: { practical: '3' } }, { practical_groups: 4 })
    expect(toRowIn(e).practical_groups).toBe(4)
    expect(rowsToSend([e, row('existing')])).toEqual([e])
  })
  it('the class-wide setter touches only new rows', () => {
    const rows = [
      row('existing', {}, { practical_groups: 4, ...withPractical }),
      row('manual', {}, { practical_groups: 3, ...withPractical }),
      row('suggested', { key: 's' }, withPractical),
      row('added', { key: 'a', groups: 2 }, withPractical),
    ]
    const out = setNewRowsGroups(rows, 1)
    expect(out[0]).toBe(rows[0])
    expect(out[1]).toBe(rows[1])
    expect(out.slice(2).map(groupsOf)).toEqual([1, 1])
    expect(groupsOf(out[0])).toBe(4)
  })
  it('the class-wide control shows a shared choice, else nothing', () => {
    const courses = new Map([[9, { id: 9 } as Course]])
    const a = row('suggested', { key: 'a' }, withPractical)
    const b = row('suggested', { key: 'b', groups: 1 }, withPractical)
    expect(commonGroups([a], courses)).toBe(2)
    expect(commonGroups([a, b], courses)).toBeNull()
    expect(commonGroups([setNewRowsGroups([a, b], 1)[0], b], courses)).toBe(1)
    // a row without practicals, an existing row and a manual row do not count
    const none = row(
      'suggested',
      { key: 'n', groups: 1 },
      {
        practical_periods: 0,
        resolved: resolvedWith(0),
      },
    )
    expect(commonGroups([a, none, row('existing')], courses)).toBe(2)
  })
  it('choosing groups makes a new row dirty', () => {
    const start = [row('suggested')]
    expect(isDirty(start, start)).toBe(false)
    expect(isDirty([{ ...start[0], groups: 1 }], start)).toBe(true)
  })
})
