/**
 * Pure helpers for the "Offer electives" dialog: the editable draft, the dirty check, the body
 * that is sent, the sections the candidates are grouped into and the live seat check.
 * Nothing here reads the server or the screen. Depends on: lib/api (types), lib/copy.
 */
import type { Schemas } from '@/lib/api'
import { copy } from '@/lib/copy'

/** `other` is a hand-added course (core, research, untyped) kept visible on the class. */
export type Kind = Schemas['CandidateOut']['kind'] | 'other'
export type Candidate = Omit<Schemas['CandidateOut'], 'kind'> & { kind: Kind }
export type ElectiveOffers = Omit<Schemas['ElectiveOffersOut'], 'candidates'> & {
  candidates: Candidate[]
}
export type ElectiveOffersBody = Schemas['ElectiveOffersIn']

/** What the user has typed so far. Numbers are kept as text so a half-typed field is allowed. */
export type Draft = {
  offers: Record<
    number,
    {
      offered: boolean
      enrolled: string
      /** Set only when the user touched the Lecture groups chooser for this row. */
      lectureGroups?: string[]
    }
  >
  tracks: Record<string, string>
}

export const KIND_ORDER: Kind[] = ['elective', 'skill', 'open_elective', 'generic', 'other']

const text = (n: number | null) => (n == null ? '' : String(n))

/** "" -> null, "12" -> 12. Anything that is not a whole number counts as nothing typed. */
export function parseCount(s: string): number | null {
  const t = s.trim()
  return /^\d+$/.test(t) ? Number(t) : null
}

export function draftFrom(state: ElectiveOffers): Draft {
  return {
    offers: Object.fromEntries(
      state.candidates.map((c) => [
        c.course_id,
        { offered: c.offered, enrolled: text(c.enrolled) },
      ]),
    ),
    tracks: Object.fromEntries(state.tracks.map((t) => [t.track, text(t.students)])),
  }
}

/** The number that counts for a row: nothing for a row that is not ticked. */
function effectiveEnrolled(offered: boolean, enrolled: number | null): number | null {
  return offered ? enrolled : null
}

function changedOffers(state: ElectiveOffers, draft: Draft) {
  const out: Schemas['OfferIn'][] = []
  for (const c of state.candidates) {
    const d = draft.offers[c.course_id]
    if (!d) continue
    const now = effectiveEnrolled(d.offered, parseCount(d.enrolled))
    const was = effectiveEnrolled(c.offered, c.enrolled)
    const groups = changedLectureGroups(state, c, d)
    if (d.offered !== c.offered || now !== was || groups)
      out.push({
        course_id: c.course_id,
        offered: d.offered,
        enrolled: now,
        ...(groups ? { lecture_groups: groups } : {}),
      })
  }
  return out
}

function changedTracks(state: ElectiveOffers, draft: Draft) {
  const out: Record<string, number | null> = {}
  for (const t of state.tracks) {
    const now = parseCount(draft.tracks[t.track] ?? '')
    if (now !== t.students) out[t.track] = now
  }
  return out
}

/** The body to send: only what differs from the state the dialog was opened with. */
export function buildBody(state: ElectiveOffers, draft: Draft): ElectiveOffersBody {
  return { offers: changedOffers(state, draft), track_students: changedTracks(state, draft) }
}

export function isDirty(state: ElectiveOffers, draft: Draft): boolean {
  const b = buildBody(state, draft)
  return (b.offers?.length ?? 0) > 0 || Object.keys(b.track_students ?? {}).length > 0
}

/** How many courses the draft offers. */
export function offeredCount(draft: Draft): number {
  return Object.values(draft.offers).filter((o) => o.offered).length
}

/** The most sections whose every grouping is listed (15 groupings for 4 sections). */
const LIST_ALL_UP_TO = 4
/** Above this the best grouping is not searched for; only the two simple ones are tried. */
const SEARCH_UP_TO = 8

export type GroupChoice = {
  /** The lecture groups, each a "+"-joined list of sections, e.g. ["A+B", "C"]. */
  groups: string[]
  /** "A+B | C". Also the key of the choice. */
  label: string
  /** Estimated students in each group. */
  sizes: number[]
  /** True when no group is bigger than the limit. */
  fits: boolean
  suggested: boolean
}

/** Every way to split the items into unordered groups; groups and items keep their order. */
export function partitions<T>(items: T[]): T[][][] {
  const idx = (rest: number[]): number[][][] => {
    if (rest.length === 0) return [[]]
    const [first, ...others] = rest
    const out: number[][][] = []
    for (const p of idx(others)) {
      out.push([[first], ...p])
      for (let i = 0; i < p.length; i++)
        out.push([...p.slice(0, i), [first, ...p[i]], ...p.slice(i + 1)])
    }
    return out
  }
  return idx(items.map((_, i) => i)).map((p) =>
    [...p].sort((a, b) => a[0] - b[0]).map((g) => g.map((i) => items[i])),
  )
}

const groupLabel = (groups: string[]) => groups.join(' | ')

/** Students in a group of sections, unrounded: students * (sections in the group) / (all sections). */
function estimate(students: number, part: number, all: number): number {
  return (students * part) / (all || 1)
}

/** Rounds half to even, as the server does for the sizes it shows. */
function roundHalfEven(x: number): number {
  const f = Math.floor(x)
  const d = x - f
  if (d < 0.5) return f
  if (d > 0.5) return f + 1
  return f % 2 === 0 ? f : f + 1
}

/**
 * The biggest estimate one lecture may have: the server's group limit (hall plus tolerance) made
 * whole. null: no limit known.
 */
export function limitFloor(limit: number | null): number {
  return limit == null ? Infinity : Math.floor(limit + 1e-9)
}

/** A group fits when its UNROUNDED estimate is within the whole-number limit. */
export function fitsLimit(estimateValue: number, limit: number | null): boolean {
  return estimateValue <= limitFloor(limit)
}

/**
 * A stored grouping such as ["B+C", "A"] in the canonical order (["A", "B+C"]), or null when it
 * does not name every section exactly once.
 */
export function normalizeGroups(
  groups: string[] | null | undefined,
  sections: { name: string }[],
): string[] | null {
  if (!groups || groups.length === 0) return null
  const order = new Map(sections.map((s, i) => [s.name, i]))
  const seen = new Set<string>()
  const parts: number[][] = []
  for (const g of groups) {
    const names = g
      .split('+')
      .map((n) => n.trim())
      .filter(Boolean)
    if (names.length === 0) return null
    const part: number[] = []
    for (const n of names) {
      const i = order.get(n)
      if (i === undefined || seen.has(n)) return null
      seen.add(n)
      part.push(i)
    }
    parts.push(part.sort((a, b) => a - b))
  }
  if (seen.size !== sections.length) return null
  return parts.sort((a, b) => a[0] - b[0]).map((p) => p.map((i) => sections[i].name).join('+'))
}

/** Lexicographic order of two groupings given as lists of section positions. */
function compareParts(a: number[][], b: number[][]): number {
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    const x = a[i]
    const y = b[i]
    for (let j = 0; j < Math.min(x.length, y.length); j++) if (x[j] !== y[j]) return x[j] - y[j]
    if (x.length !== y.length) return x.length - y.length
  }
  return a.length - b.length
}

/**
 * Every way the sections can be grouped into lectures, with the students estimated from the
 * number typed. `limit` is the group limit the server sends (null: no limit known); a group fits
 * when its unrounded estimate is at most that limit made whole.
 * The suggested one (the same rule as the server): the fewest groups that all fit, then the
 * smallest biggest group, then the grouping that comes first with the sections in the class's own
 * order; when none fits, one group per section.
 * Order: the suggested one, then the ones that fit (fewest groups, smallest biggest group), then
 * the ones that do not (smallest biggest group). With more than four sections only the suggested
 * one and "one lecture per section" are listed. `current` (the subject's own grouping) is added
 * when it is not in the list. Fewer than two sections: nothing to choose.
 */
export function groupChoices(
  sections: { name: string; students: number }[],
  students: number,
  limit: number | null,
  current?: string[] | null,
): GroupChoice[] {
  const n = sections.length
  if (n < 2) return []
  const total = sections.reduce((a, s) => a + s.students, 0)
  type Entry = { part: number[][]; est: number[]; choice: GroupChoice }
  const make = (part: number[][]): Entry => {
    const est = part.map((g) =>
      estimate(
        students,
        g.reduce((a, i) => a + sections[i].students, 0),
        total,
      ),
    )
    const groups = part.map((g) => g.map((i) => sections[i].name).join('+'))
    return {
      part,
      est,
      choice: {
        groups,
        label: groupLabel(groups),
        sizes: est.map(roundHalfEven),
        fits: est.every((e) => fitsLimit(e, limit)),
        suggested: false,
      },
    }
  }
  const positions = sections.map((_, i) => i)
  const apart = make(positions.map((i) => [i]))
  const together = make([positions])
  const all: Entry[] = n <= SEARCH_UP_TO ? partitions(positions).map(make) : [together, apart]
  const big = (e: Entry) => Math.max(...e.est)
  const rank = (a: Entry, b: Entry) => {
    if (a.choice.fits !== b.choice.fits) return a.choice.fits ? -1 : 1
    if (a.choice.fits && a.part.length !== b.part.length) return a.part.length - b.part.length
    return big(a) - big(b) || compareParts(a.part, b.part)
  }
  const fitting = all.filter((e) => e.choice.fits).sort(rank)
  const pick = fitting[0] ?? apart
  pick.choice.suggested = true
  const rest = (n <= LIST_ALL_UP_TO ? all : [apart])
    .filter((e) => e.choice.label !== pick.choice.label)
    .sort(rank)
  const out = [pick, ...rest].map((e) => e.choice)
  const cur = normalizeGroups(current, sections)
  if (cur && !out.some((c) => c.label === groupLabel(cur))) {
    const index = new Map(sections.map((s, i) => [s.name, i]))
    const entry = all.find((e) => e.choice.label === groupLabel(cur))
    out.splice(
      1,
      0,
      (entry ?? make(cur.map((g) => g.split('+').map((x) => index.get(x) as number)))).choice,
    )
  }
  return out
}

/** The chooser for one row: its options and the key of the one that is selected by default. */
export type LectureGroupsView = { choices: GroupChoice[]; defaultKey: string; limit: number | null }

/**
 * What the Lecture groups chooser shows for a row, or null when there is no chooser: the row is
 * not ticked, has no classes, the class has one section only, or no number of students is typed.
 */
export function lectureGroupsView(
  state: ElectiveOffers,
  c: Candidate,
  d: { offered: boolean; enrolled: string },
): LectureGroupsView | null {
  // A practical-only or tutorial-only course has no lectures to group.
  if ((c as { has_lecture?: boolean }).has_lecture === false) return null
  if (!d.offered || c.no_classes || state.sections.length < 2) return null
  const students = parseCount(d.enrolled)
  if (students == null) return null
  const limit = state.group_limit ?? null
  const choices = groupChoices(state.sections, students, limit, c.lecture_groups)
  const cur = normalizeGroups(c.lecture_groups, state.sections)
  const defaultKey = cur ? groupLabel(cur) : (choices.find((x) => x.suggested) ?? choices[0]).label
  return { choices, defaultKey, limit }
}

/**
 * The groups to send for a row, or undefined: only when the user picked something other than what
 * the chooser starts with, so an untouched row keeps the server's own choice.
 */
function changedLectureGroups(
  state: ElectiveOffers,
  c: Candidate,
  d: Draft['offers'][number],
): string[] | undefined {
  if (!d.lectureGroups) return undefined
  const view = lectureGroupsView(state, c, d)
  if (!view) return undefined
  const picked = normalizeGroups(d.lectureGroups, state.sections)
  if (!picked || groupLabel(picked) === view.defaultKey) return undefined
  return picked
}

/**
 * Lines from a save that say an elective's lecture groups were not changed (the subject already
 * has teachers or placed classes). Only lines that start with a ticked elective's name count.
 */
export function lectureGroupNotes(candidates: Candidate[], lines: string[]): string[] {
  return lines.filter(
    (l) =>
      /not changed/i.test(l) &&
      candidates.some(
        (c) => l.startsWith(c.name) || (c.code != null && l.startsWith(`${c.code} ${c.name}`)),
      ),
  )
}

export type Section = {
  kind: Kind
  rows: Candidate[]
  ticked: number
  total: number
  /** Rows split by their group name; only one unnamed part when no row has a group. */
  parts: { group: string; rows: Candidate[] }[]
  /** True when the muted group sub headings should be shown. */
  grouped: boolean
}

/** Candidates in the fixed section order; a section with no candidates is left out. */
export function groupCandidates(
  candidates: Candidate[],
  isOffered: (c: Candidate) => boolean,
): Section[] {
  const out: Section[] = []
  for (const kind of KIND_ORDER) {
    const rows = candidates.filter((c) => c.kind === kind)
    if (rows.length === 0) continue
    const grouped = kind === 'elective' && rows.some((r) => r.group.trim() !== '')
    const parts: Section['parts'] = []
    if (grouped) {
      for (const r of rows) {
        const g = r.group.trim()
        let part = parts.find((p) => p.group === g)
        if (!part) parts.push((part = { group: g, rows: [] }))
        part.rows.push(r)
      }
    } else parts.push({ group: '', rows })
    out.push({
      kind,
      rows,
      ticked: rows.filter(isOffered).length,
      total: rows.length,
      parts,
      grouped,
    })
  }
  return out
}

/** "3 L + 1 T + 2 P"; zeros are left out; "no classes" when the syllabus has none. */
export function periodsLabel(
  c: Pick<Candidate, 'lecture' | 'tutorial' | 'practical' | 'no_classes'>,
) {
  const parts = [
    [c.lecture, 'L'],
    [c.tutorial, 'T'],
    [c.practical, 'P'],
  ]
    .filter(([n]) => typeof n === 'number' && n > 0)
    .map(([n, l]) => `${n} ${l}`)
  if (c.no_classes || parts.length === 0) return copy.classes.offerElectives.noClassesShort
  return parts.join(' + ')
}

export type Tone = 'ok' | 'warn' | 'info'
export type CheckLine = { tone: Tone; text: string }
export type SeatCheck = {
  /** Seats the students need, or null when it can not be worked out yet. */
  expected: number | null
  offered: number
  skillExpected: number | null
  skillOffered: number
  lines: CheckLine[]
}

/** One side of a comparison in plain words, or null when the numbers match. */
function gap(expected: number, offered: number): string | null {
  const t = copy.classes.offerElectives
  if (offered < expected) return t.short(expected - offered)
  if (offered > expected) return t.extra(offered - expected)
  return null
}

/** Live check of the seats against what the students need. Advice only; never blocks Save. */
export function checkSeats(state: ElectiveOffers, draft: Draft): SeatCheck {
  const t = copy.classes.offerElectives
  let offered = 0
  let skillOffered = 0
  let missing = 0
  for (const c of state.candidates) {
    // Hand-added courses are not elective seats, so they never count.
    if (c.kind === 'other') continue
    const d = draft.offers[c.course_id]
    if (!d?.offered) continue
    const n = parseCount(d.enrolled)
    if (n == null) {
      if (!c.no_classes) missing += 1
      continue
    }
    if (c.kind === 'skill') skillOffered += n
    else offered += n
  }

  const lines: CheckLine[] = []
  let expected: number | null = null
  let breakdown = ''
  const noTrackNumber: string[] = []
  // A track that takes no electives needs no number.
  const relevant = state.tracks.filter((tr) => tr.electives > 0)

  if (state.tracks.length > 0) {
    const parts: string[] = []
    let sum = 0
    for (const tr of relevant) {
      const students = parseCount(draft.tracks[tr.track] ?? '')
      if (students == null) {
        noTrackNumber.push(tr.track)
        continue
      }
      sum += students * tr.electives
      parts.push(`${tr.electives} x ${students}`)
    }
    // Only a full picture can be compared: a track without a number would make it look short.
    if (relevant.length > 0 && noTrackNumber.length === 0) expected = sum
    breakdown = parts.join(' + ')
  } else if (state.per_student != null && state.strength > 0) {
    expected = state.strength * state.per_student
    breakdown = `${state.per_student} x ${state.strength}`
  }

  const hasSkill = state.candidates.some((c) => c.kind === 'skill')
  const skillExpected = hasSkill ? state.check.skill_expected : null

  // A ticked row without a number would make the offered seats look too small.
  const comparisons: { gap: string | null; line: string }[] = []
  if (missing === 0) {
    if (expected != null) {
      const g = gap(expected, offered)
      comparisons.push({ gap: g, line: t.seatsLine(expected, breakdown, offered, g ?? '') })
    }
    if (skillExpected != null) {
      const g = gap(skillExpected, skillOffered)
      comparisons.push({ gap: g, line: t.skillLine(skillExpected, skillOffered, g ?? '') })
    }
  }

  if (relevant.length > 0 && noTrackNumber.length === relevant.length)
    lines.push({ tone: 'info', text: t.addTrackStudents })
  else if (noTrackNumber.length > 0)
    for (const tr of noTrackNumber) lines.push({ tone: 'warn', text: t.trackNoNumber(tr) })

  const off = comparisons.filter((c) => c.gap != null)
  for (const c of off) lines.push({ tone: 'warn', text: c.line })
  if (comparisons.length > 0 && off.length === 0) lines.push({ tone: 'ok', text: t.adds })

  if (missing > 0 && (state.tracks.length > 0 || state.per_student != null))
    lines.push({ tone: 'warn', text: t.noNumber(missing) })

  return { expected, offered, skillExpected, skillOffered, lines }
}

/**
 * Changes whenever the real options change. The Offer electives dialog can swap an elective or
 * change a number without moving the class's rev or option count, so the older options editor is
 * keyed on this to never keep stale rows.
 */
export function optionsSignature(
  options: { id: number; key: string; course_id: number; enrolled?: number | null }[],
): string {
  return options.map((o) => `${o.id}:${o.key}:${o.course_id}:${o.enrolled ?? ''}`).join('|')
}
