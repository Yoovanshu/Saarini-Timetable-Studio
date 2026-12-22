/** Unit tests for the pure helpers of the "Offer electives" dialog. */
import { ApiError } from '@/lib/api'
import { errorMessage } from '@/lib/errors'
import {
  buildBody,
  checkSeats,
  type Candidate,
  type Draft,
  draftFrom,
  type ElectiveOffers,
  groupCandidates,
  groupChoices,
  fitsLimit,
  isDirty,
  lectureGroupNotes,
  lectureGroupsView,
  normalizeGroups,
  optionsSignature,
  partitions,
  parseCount,
  periodsLabel,
} from '@/features/classes/elective-offers'

const cand = (over: Partial<Candidate> & { course_id: number }): Candidate => ({
  code: `C${over.course_id}`,
  name: `Course ${over.course_id}`,
  kind: 'elective',
  group: '',
  lecture: 3,
  tutorial: 0,
  practical: 0,
  offered: false,
  key: null,
  enrolled: null,
  has_subject: false,
  placed: false,
  no_classes: false,
  has_lecture: true,
  group_options: [],
  lecture_groups: null,
  ...over,
})

const state = (over: Partial<ElectiveOffers> = {}): ElectiveOffers => ({
  cohort_id: 1,
  label: 'BBA Sem V',
  strength: 179,
  semester: 5,
  term_parity: 'odd',
  candidates: [],
  tracks: [],
  per_student: null,
  check: {
    seats_expected: null,
    seats_offered: 0,
    skill_expected: null,
    skill_offered: 0,
    lines: [],
  },
  sections: [],
  largest_hall: null,
  group_limit: null,
  ...over,
})

const tracked = () =>
  state({
    tracks: [
      { track: 'T1', electives: 3, extra_credits: 0, students: null },
      { track: 'T2', electives: 2, extra_credits: 0, students: null },
      { track: 'T3', electives: 1, extra_credits: 2, students: null },
    ],
    candidates: [cand({ course_id: 1 }), cand({ course_id: 2 })],
  })

const withDraft = (s: ElectiveOffers, tracks: Record<string, string>, offers: Draft['offers']) =>
  ({
    tracks: { ...draftFrom(s).tracks, ...tracks },
    offers: { ...draftFrom(s).offers, ...offers },
  }) as Draft

describe('parseCount', () => {
  it('reads whole numbers and treats the rest as nothing typed', () => {
    expect(parseCount('42')).toBe(42)
    expect(parseCount(' 7 ')).toBe(7)
    expect(parseCount('')).toBeNull()
    expect(parseCount('abc')).toBeNull()
    expect(parseCount('1.5')).toBeNull()
  })
})

describe('periodsLabel', () => {
  it('omits zeros', () => {
    expect(periodsLabel(cand({ course_id: 1, lecture: 3, tutorial: 1, practical: 2 }))).toBe(
      '3 L + 1 T + 2 P',
    )
    expect(periodsLabel(cand({ course_id: 1, lecture: 3, tutorial: 0, practical: null }))).toBe(
      '3 L',
    )
  })
  it('says no classes', () => {
    expect(periodsLabel(cand({ course_id: 1, no_classes: true }))).toBe('no classes')
    expect(
      periodsLabel(cand({ course_id: 1, lecture: null, tutorial: null, practical: null })),
    ).toBe('no classes')
  })
})

describe('checkSeats with tracks', () => {
  it('works out the seats and says how many are short', () => {
    const s = tracked()
    const d = withDraft(
      s,
      { T1: '179', T2: '38', T3: '12' },
      {
        1: { offered: true, enrolled: '500' },
        2: { offered: true, enrolled: '104' },
      },
    )
    const c = checkSeats(s, d)
    expect(c.expected).toBe(625)
    expect(c.offered).toBe(604)
    expect(c.lines).toEqual([
      {
        tone: 'warn',
        text: 'Students need about 625 elective seats (3 x 179 + 2 x 38 + 1 x 12) but 604 are offered: 21 short.',
      },
    ])
  })
  it('says how many are more than needed', () => {
    const s = tracked()
    const d = withDraft(
      s,
      { T1: '10', T2: '10', T3: '10' },
      {
        1: { offered: true, enrolled: '100' },
      },
    )
    expect(checkSeats(s, d).lines[0].text).toBe(
      'Students need about 60 elective seats (3 x 10 + 2 x 10 + 1 x 10) but 100 are offered: 40 more than needed.',
    )
  })
  it('says the numbers add up when they match', () => {
    const s = tracked()
    const d = withDraft(
      s,
      { T1: '10', T2: '10', T3: '10' },
      {
        1: { offered: true, enrolled: '60' },
      },
    )
    expect(checkSeats(s, d).lines).toEqual([{ tone: 'ok', text: 'The numbers add up.' }])
  })
  it('asks for the students when no track has a number', () => {
    const s = tracked()
    const c = checkSeats(s, draftFrom(s))
    expect(c.expected).toBeNull()
    expect(c.lines).toEqual([
      { tone: 'info', text: 'Add each track’s students to check the seats.' },
    ])
  })
  it('names a track with no number and does not compare yet', () => {
    const s = tracked()
    const d = withDraft(s, { T1: '10', T2: '10' }, { 1: { offered: true, enrolled: '5' } })
    const c = checkSeats(s, d)
    expect(c.expected).toBeNull()
    expect(c.lines.map((l) => l.text)).toEqual(['Track T3 has no student number yet.'])
  })
  it('counts ticked rows with no number, and leaves skill seats out of the elective total', () => {
    const s = tracked()
    s.candidates.push(cand({ course_id: 3, kind: 'skill' }))
    const d = withDraft(
      s,
      { T1: '1', T2: '1', T3: '1' },
      {
        1: { offered: true, enrolled: '6' },
        2: { offered: true, enrolled: '' },
        3: { offered: true, enrolled: '9' },
      },
    )
    const c = checkSeats(s, d)
    expect(c.offered).toBe(6)
    expect(c.skillOffered).toBe(9)
    expect(c.lines.map((l) => l.text)).toEqual(['1 ticked elective has no number of students yet.'])
  })
})

describe('checkSeats with a per-student count', () => {
  it('uses the class strength', () => {
    const s = state({ per_student: 3, candidates: [cand({ course_id: 1 })] })
    const d = withDraft(s, {}, { 1: { offered: true, enrolled: '500' } })
    expect(checkSeats(s, d).lines[0].text).toBe(
      'Students need about 537 elective seats (3 x 179) but 500 are offered: 37 short.',
    )
  })
})

describe('checkSeats with nothing known', () => {
  it('says nothing', () => {
    const s = state({ candidates: [cand({ course_id: 1 })] })
    const d = withDraft(s, {}, { 1: { offered: true, enrolled: '' } })
    expect(checkSeats(s, d).lines).toEqual([])
  })
  it('checks skill seats when the server knows how many are needed', () => {
    const s = state({
      candidates: [cand({ course_id: 1, kind: 'skill' })],
      check: {
        seats_expected: null,
        seats_offered: 0,
        skill_expected: 179,
        skill_offered: 0,
        lines: [],
      },
    })
    const d = withDraft(s, {}, { 1: { offered: true, enrolled: '170' } })
    expect(checkSeats(s, d).lines[0].text).toBe(
      'Skill courses: students need about 179 seats but 170 are offered: 9 short.',
    )
  })
})

describe('dirty check and body', () => {
  const s = state({
    tracks: [
      { track: 'T1', electives: 3, extra_credits: 0, students: 40 },
      { track: 'T3', electives: 1, extra_credits: 0, students: null },
    ],
    candidates: [
      cand({ course_id: 1, offered: true, enrolled: 30 }),
      cand({ course_id: 2 }),
      cand({ course_id: 3, offered: true, enrolled: 20 }),
    ],
  })
  it('is clean for an untouched draft', () => {
    expect(isDirty(s, draftFrom(s))).toBe(false)
    expect(buildBody(s, draftFrom(s))).toEqual({ offers: [], track_students: {} })
  })
  it('sends only the rows and tracks that changed', () => {
    const d = draftFrom(s)
    d.offers[1] = { offered: true, enrolled: '35' } // number changed
    d.offers[2] = { offered: true, enrolled: '10' } // newly ticked
    d.offers[3] = { offered: false, enrolled: '20' } // unticked
    d.tracks.T3 = '12'
    expect(isDirty(s, d)).toBe(true)
    expect(buildBody(s, d)).toEqual({
      offers: [
        { course_id: 1, offered: true, enrolled: 35 },
        { course_id: 2, offered: true, enrolled: 10 },
        { course_id: 3, offered: false, enrolled: null },
      ],
      track_students: { T3: 12 },
    })
  })
  it('lets a track number be cleared', () => {
    const d = draftFrom(s)
    d.tracks.T1 = ''
    expect(buildBody(s, d).track_students).toEqual({ T1: null })
  })
  it('is clean again when a change is typed back', () => {
    const d = draftFrom(s)
    d.offers[2] = { offered: true, enrolled: '10' }
    d.offers[2] = { offered: false, enrolled: '10' }
    expect(isDirty(s, d)).toBe(false)
  })
})

describe('groupCandidates', () => {
  const rows = [
    cand({ course_id: 1, kind: 'generic' }),
    cand({ course_id: 2, kind: 'elective', group: 'Finance' }),
    cand({ course_id: 3, kind: 'skill' }),
    cand({ course_id: 4, kind: 'elective', group: 'Marketing' }),
    cand({ course_id: 5, kind: 'elective', group: 'Finance' }),
  ]
  it('orders the sections, counts the ticks and leaves out empty sections', () => {
    const s = groupCandidates(rows, (c) => c.course_id === 2 || c.course_id === 3)
    expect(s.map((x) => [x.kind, x.ticked, x.total])).toEqual([
      ['elective', 1, 3],
      ['skill', 1, 1],
      ['generic', 0, 1],
    ])
  })
  it('splits discipline electives by group when any row has one', () => {
    const [e, skill] = groupCandidates(rows, () => false)
    expect(e.grouped).toBe(true)
    expect(e.parts.map((p) => [p.group, p.rows.map((r) => r.course_id)])).toEqual([
      ['Finance', [2, 5]],
      ['Marketing', [4]],
    ])
    expect(skill.grouped).toBe(false)
    expect(skill.parts).toHaveLength(1)
  })
})

describe('checkSeats guards', () => {
  it('skips the skill comparison when the class has no skill course', () => {
    const s = state({
      per_student: 1,
      candidates: [cand({ course_id: 1 })],
      check: {
        seats_expected: null,
        seats_offered: 0,
        skill_expected: 50,
        skill_offered: 0,
        lines: [],
      },
    })
    const d = withDraft(s, {}, { 1: { offered: true, enrolled: '179' } })
    const c = checkSeats(s, d)
    expect(c.skillExpected).toBeNull()
    expect(c.lines).toEqual([{ tone: 'ok', text: 'The numbers add up.' }])
  })
  it('does not compare when the class has no students', () => {
    const s = state({ strength: 0, per_student: 3, candidates: [cand({ course_id: 1 })] })
    const d = withDraft(s, {}, { 1: { offered: true, enrolled: '5' } })
    const c = checkSeats(s, d)
    expect(c.expected).toBeNull()
    expect(c.lines).toEqual([])
  })
  it('ignores a track with no electives and no number', () => {
    const s = state({
      tracks: [
        { track: 'T1', electives: 2, extra_credits: 0, students: null },
        { track: 'T0', electives: 0, extra_credits: 0, students: null },
      ],
      candidates: [cand({ course_id: 1 })],
    })
    const d = withDraft(s, { T1: '10' }, { 1: { offered: true, enrolled: '20' } })
    const c = checkSeats(s, d)
    expect(c.expected).toBe(20)
    expect(c.lines).toEqual([{ tone: 'ok', text: 'The numbers add up.' }])
  })
  it('shows only the no-number line while a ticked row is blank', () => {
    const s = tracked()
    const d = withDraft(
      s,
      { T1: '10', T2: '10', T3: '10' },
      {
        1: { offered: true, enrolled: '5' },
        2: { offered: true, enrolled: '' },
      },
    )
    expect(checkSeats(s, d).lines.map((l) => l.text)).toEqual([
      '1 ticked elective has no number of students yet.',
    ])
  })
  it('does not count hand-added courses in any seats', () => {
    const s = state({
      per_student: 1,
      candidates: [cand({ course_id: 1 }), cand({ course_id: 2, kind: 'other' })],
    })
    const d = withDraft(
      s,
      {},
      {
        1: { offered: true, enrolled: '100' },
        2: { offered: true, enrolled: '' },
      },
    )
    const c = checkSeats(s, d)
    expect(c.offered).toBe(100)
    expect(c.lines[0].text).toBe(
      'Students need about 179 elective seats (1 x 179) but 100 are offered: 79 short.',
    )
  })
})

describe('groupCandidates with hand-added courses', () => {
  it('puts them in a last section', () => {
    const s = groupCandidates(
      [cand({ course_id: 1, kind: 'other' }), cand({ course_id: 2, kind: 'generic' })],
      () => true,
    )
    expect(s.map((x) => x.kind)).toEqual(['generic', 'other'])
  })
})

describe('optionsSignature', () => {
  it('changes when an enrolled number or a course changes, not otherwise', () => {
    const a = [{ id: 1, key: 'A', course_id: 5, enrolled: 30 }]
    expect(optionsSignature(a)).toBe(optionsSignature([{ ...a[0] }]))
    expect(optionsSignature(a)).not.toBe(optionsSignature([{ ...a[0], enrolled: 31 }]))
    expect(optionsSignature(a)).not.toBe(optionsSignature([{ ...a[0], course_id: 6 }]))
    expect(optionsSignature(a)).not.toBe(optionsSignature([{ ...a[0], enrolled: null }]))
  })
})

describe('server errors in the dialog', () => {
  it.each(['elective_placed', 'elective_shared', 'elective_in_codes', 'elective_published'])(
    'shows the message as it comes for %s',
    (code) => {
      expect(errorMessage(new ApiError(409, code, 'Course 101 can not be removed.'))).toBe(
        'Course 101 can not be removed.',
      )
    },
  )
})

const three = [
  { name: 'A', students: 148 },
  { name: 'B', students: 135 },
  { name: 'C', students: 145 },
]
const labels = (cs: { label: string }[]) => cs.map((c) => c.label)

describe('partitions', () => {
  it('lists the 5 ways to group 3 sections', () => {
    const p = partitions(['A', 'B', 'C']).map((x) => x.map((g) => g.join('+')).join(' | '))
    expect(p.sort()).toEqual(['A | B | C', 'A | B+C', 'A+B | C', 'A+B+C', 'A+C | B'].sort())
  })
  it('lists the 15 ways to group 4 sections, each section once, groups in order', () => {
    const p = partitions(['A', 'B', 'C', 'D'])
    expect(p).toHaveLength(15)
    for (const part of p) {
      expect(part.flat().sort()).toEqual(['A', 'B', 'C', 'D'])
      const firsts = part.map((g) => g[0])
      expect([...firsts].sort()).toEqual(firsts)
    }
  })
  it('has one way for one section and none for nothing but the empty grouping', () => {
    expect(partitions(['A'])).toEqual([[['A']]])
    expect(partitions([])).toEqual([[]])
  })
})

describe('groupChoices', () => {
  it('estimates the students of each group from the typed number', () => {
    const c = groupChoices(three, 289, 200)
    const ab = c.find((x) => x.label === 'A+B | C')
    expect(ab?.sizes).toEqual([191, 98])
    expect(c.find((x) => x.label === 'A+B+C')?.sizes).toEqual([289])
  })
  it('suggests A | B+C with limit 200 and A+B+C does not fit', () => {
    const c = groupChoices(three, 289, 200)
    expect(c[0]).toMatchObject({ label: 'A | B+C', sizes: [100, 189], fits: true, suggested: true })
    expect(c.filter((x) => x.suggested)).toHaveLength(1)
    expect(c.find((x) => x.label === 'A+B+C')?.fits).toBe(false)
  })
  it('suggests A | B | C with limit 180', () => {
    const c = groupChoices(three, 289, 180)
    expect(c[0]).toMatchObject({ label: 'A | B | C', sizes: [100, 91, 98], fits: true })
    expect(c[0].suggested).toBe(true)
  })
  it('suggests all together when it fits, and when no limit is known', () => {
    expect(groupChoices(three, 289, 300)[0].label).toBe('A+B+C')
    expect(groupChoices(three, 289, null)[0].label).toBe('A+B+C')
    expect(groupChoices(three, 289, null).every((x) => x.fits)).toBe(true)
  })
  it('orders suggested first, then fitting by fewest groups and smallest biggest, then the rest', () => {
    const c = groupChoices(three, 289, 200)
    expect(labels(c)).toEqual(['A | B+C', 'A+B | C', 'A+C | B', 'A | B | C', 'A+B+C'])
    expect(c.map((x) => x.fits)).toEqual([true, true, true, true, false])
    const tight = groupChoices(three, 289, 180)
    expect(labels(tight)).toEqual(['A | B | C', 'A | B+C', 'A+B | C', 'A+C | B', 'A+B+C'])
    expect(tight.map((x) => x.fits)).toEqual([true, false, false, false, false])
  })
  it('suggests the smallest biggest group when nothing fits', () => {
    const c = groupChoices(three, 289, 50)
    expect(c[0]).toMatchObject({ label: 'A | B | C', suggested: true, fits: false })
  })
  it('has no choices for one section', () => {
    expect(groupChoices([{ name: 'A', students: 100 }], 50, 100)).toEqual([])
  })
  it('lists only the suggested one and one lecture per section above four sections', () => {
    const five = ['A', 'B', 'C', 'D', 'E'].map((name) => ({ name, students: 60 }))
    const c = groupChoices(five, 300, 130)
    expect(c[0].suggested).toBe(true)
    expect(c[0].fits).toBe(true)
    expect(labels(c)).toHaveLength(2)
    expect(labels(c)[1]).toBe('A | B | C | D | E')
    // when one lecture per section is itself the suggestion, it is listed once
    expect(labels(groupChoices(five, 300, 60))).toEqual(['A | B | C | D | E'])
  })
  it('adds the existing grouping when it is not in the list', () => {
    const five = ['A', 'B', 'C', 'D', 'E'].map((name) => ({ name, students: 60 }))
    const c = groupChoices(five, 300, 130, ['A+B+C', 'D+E'])
    expect(labels(c)).toContain('A+B+C | D+E')
  })
})

describe('groupChoices follows the server rule', () => {
  const sized = (...n: number[]) => n.map((students, i) => ({ name: 'ABCDEFGH'[i], students }))
  it('breaks a tie in favour of the first grouping: equal sections give A | B+C', () => {
    const c = groupChoices(sized(60, 60, 60), 150, 111)
    expect(c[0]).toMatchObject({ label: 'A | B+C', sizes: [50, 100], fits: true, suggested: true })
    expect(c[1].label).toBe('A+B | C')
  })
  it('uses one group per section when nothing fits', () => {
    const c = groupChoices(sized(100, 30, 30), 160, 50)
    expect(c[0]).toMatchObject({ label: 'A | B | C', fits: false, suggested: true })
    expect(c.filter((x) => x.fits)).toHaveLength(0)
  })
  it('five sections of 52 and 251 students with limit 100: no pair fits, one each does', () => {
    const c = groupChoices(sized(52, 52, 52, 52, 52), 251, 100)
    expect(c[0]).toMatchObject({ label: 'A | B | C | D | E', sizes: [50, 50, 50, 50, 50] })
    expect(c[0].fits).toBe(true)
    // one lecture per section is the suggestion, so it is listed once
    expect(c).toHaveLength(1)
  })
  it('decides the fit on the unrounded estimate against the whole-number limit', () => {
    expect(fitsLimit(111.05, 111.11)).toBe(false)
    expect(fitsLimit(111, 111.11)).toBe(true)
    expect(fitsLimit(500, null)).toBe(true)
    const twenty = Array.from({ length: 20 }, (_, i) => ({ name: `S${i}`, students: 1 }))
    const c = groupChoices(twenty, 2221, 111.11)
    expect(c[0].sizes[0]).toBe(111)
    expect(c[0].fits).toBe(false)
  })
  it('shows rounded sizes but fits on the real estimate', () => {
    // 150 * 70 / 140 = 75 exactly; 151 * 70 / 140 = 75.5 shows as 76 (half to even) and fits 75
    const c = groupChoices(sized(70, 70), 151, 75)
    expect(c.find((x) => x.label === 'A | B')?.sizes).toEqual([76, 76])
    expect(c.find((x) => x.label === 'A | B')?.fits).toBe(false)
  })
})

describe('normalizeGroups', () => {
  it('puts a stored grouping in the usual order', () => {
    expect(normalizeGroups(['B+C', 'A'], three)).toEqual(['A', 'B+C'])
    expect(normalizeGroups(['C+A', 'B'], three)).toEqual(['A+C', 'B'])
  })
  it('refuses groupings that do not cover each section once', () => {
    expect(normalizeGroups(['A', 'B'], three)).toBeNull()
    expect(normalizeGroups(['A', 'A+B+C'], three)).toBeNull()
    expect(normalizeGroups(['A', 'X+B+C'], three)).toBeNull()
    expect(normalizeGroups(null, three)).toBeNull()
  })
})

describe('Lecture groups chooser', () => {
  const sectioned = (cands: Candidate[], over: Partial<ElectiveOffers> = {}) =>
    state({ candidates: cands, sections: three, group_limit: 200, ...over })
  const row = { offered: true, enrolled: '289' }

  it('is shown only for a ticked row of a class with two or more sections and a typed number', () => {
    const c = cand({ course_id: 1 })
    const s = sectioned([c])
    expect(lectureGroupsView(s, c, row)).not.toBeNull()
    expect(lectureGroupsView(s, c, { offered: false, enrolled: '289' })).toBeNull()
    expect(lectureGroupsView(s, c, { offered: true, enrolled: '' })).toBeNull()
    expect(lectureGroupsView(sectioned([c], { sections: [three[0]] }), c, row)).toBeNull()
    expect(lectureGroupsView(sectioned([c], { sections: [] }), c, row)).toBeNull()
    const practicalOnly = { ...c, has_lecture: false } as Candidate
    expect(lectureGroupsView(s, practicalOnly, row)).toBeNull()
    expect(lectureGroupsView(s, { ...c, has_lecture: true } as Candidate, row)).not.toBeNull()
    const none = cand({ course_id: 2, no_classes: true })
    expect(lectureGroupsView(sectioned([none]), none, row)).toBeNull()
  })
  it('starts on the suggested grouping when the subject has none', () => {
    const c = cand({ course_id: 1 })
    expect(lectureGroupsView(sectioned([c]), c, row)?.defaultKey).toBe('A | B+C')
    // the suggestion follows the typed number
    expect(
      lectureGroupsView(sectioned([c]), c, { offered: true, enrolled: '100' })?.defaultKey,
    ).toBe('A+B+C')
  })
  it('starts on the subject current grouping, in the usual order', () => {
    const c = cand({ course_id: 1, offered: true, enrolled: 289, lecture_groups: ['B+C', 'A'] })
    expect(lectureGroupsView(sectioned([c]), c, row)?.defaultKey).toBe('A | B+C')
    const d = cand({ course_id: 2, offered: true, enrolled: 289, lecture_groups: ['A+B', 'C'] })
    expect(lectureGroupsView(sectioned([d]), d, row)?.defaultKey).toBe('A+B | C')
  })
})

describe('buildBody with lecture groups', () => {
  const c1 = cand({ course_id: 1, offered: true, enrolled: 289, lecture_groups: ['A', 'B+C'] })
  const c2 = cand({ course_id: 2 })
  const s = state({ candidates: [c1, c2], sections: three, group_limit: 200 })
  const draft = (offers: Draft['offers']) =>
    ({ tracks: {}, offers: { ...draftFrom(s).offers, ...offers } }) as Draft

  it('sends nothing for an untouched row', () => {
    expect(buildBody(s, draft({}))).toEqual({ offers: [], track_students: {} })
    expect(isDirty(s, draft({}))).toBe(false)
  })
  it('sends only the groups of a row whose chooser was changed', () => {
    const d = draft({ 1: { offered: true, enrolled: '289', lectureGroups: ['A+B', 'C'] } })
    expect(buildBody(s, d).offers).toEqual([
      { course_id: 1, offered: true, enrolled: 289, lecture_groups: ['A+B', 'C'] },
    ])
    expect(isDirty(s, d)).toBe(true)
  })
  it('does not send a pick that equals what the chooser starts with', () => {
    const d = draft({ 1: { offered: true, enrolled: '289', lectureGroups: ['A', 'B+C'] } })
    expect(buildBody(s, d).offers).toEqual([])
    expect(isDirty(s, d)).toBe(false)
  })
  it('for a newly ticked row sends groups only when they differ from the suggestion', () => {
    const same = draft({ 2: { offered: true, enrolled: '289', lectureGroups: ['A', 'B+C'] } })
    expect(buildBody(s, same).offers).toEqual([{ course_id: 2, offered: true, enrolled: 289 }])
    const other = draft({ 2: { offered: true, enrolled: '289', lectureGroups: ['A+B+C'] } })
    expect(buildBody(s, other).offers).toEqual([
      { course_id: 2, offered: true, enrolled: 289, lecture_groups: ['A+B+C'] },
    ])
  })
  it('leaves the groups out when the row is unticked or has no number', () => {
    const off = draft({ 1: { offered: false, enrolled: '289', lectureGroups: ['A+B', 'C'] } })
    expect(buildBody(s, off).offers).toEqual([{ course_id: 1, offered: false, enrolled: null }])
    const blank = draft({ 2: { offered: true, enrolled: '', lectureGroups: ['A+B+C'] } })
    expect(buildBody(s, blank).offers).toEqual([{ course_id: 2, offered: true, enrolled: null }])
  })
  it('never sends groups for a course with no lectures', () => {
    const p = { ...c2, has_lecture: false } as Candidate
    const sp = state({ candidates: [p], sections: three, group_limit: 200 })
    const d = {
      tracks: {},
      offers: { 2: { offered: true, enrolled: '289', lectureGroups: ['A+B+C'] } },
    } as Draft
    expect(buildBody(sp, d).offers).toEqual([{ course_id: 2, offered: true, enrolled: 289 }])
  })
  it('sends the new number with the groups when both changed', () => {
    const d = draft({ 1: { offered: true, enrolled: '250', lectureGroups: ['A+B+C'] } })
    expect(buildBody(s, d).offers).toEqual([
      { course_id: 1, offered: true, enrolled: 250, lecture_groups: ['A+B+C'] },
    ])
  })
})

describe('lectureGroupNotes', () => {
  const cs = [cand({ course_id: 1, name: 'Brand Management', code: 'BBA501' })]
  it('keeps only "not changed" lines that start with an elective name', () => {
    expect(
      lectureGroupNotes(cs, [
        'Brand Management: lecture groups not changed, it already has teachers.',
        'Brand Management is set.',
        'Something else not changed.',
        'The numbers add up.',
      ]),
    ).toEqual(['Brand Management: lecture groups not changed, it already has teachers.'])
  })
})
