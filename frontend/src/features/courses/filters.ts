/**
 * Courses page: which courses are shown, the counts on the filter chips, and the row order.
 * Pure functions only (no React), so they are easy to test.
 * Depends on: nothing.
 */

/** The parts of a course record these functions read. */
export type CourseLike = {
  id: number
  code: string | null
  name: string
  short_name: string
  type: string
  is_active: boolean
  credits?: number | null
  default_lecture_periods: number | null
  default_tutorial_periods: number | null
  default_practical_periods: number | null
  programme_hints?: { [key: string]: unknown }[]
}

/** Odd semesters (I, III), even semesters (II, IV), or every semester. */
export type Parity = 'odd' | 'even' | 'all'
/** Which parts a course has. */
export type Parts = 'any' | 'lecture' | 'tutorial' | 'practical'

export const ALL = 'all'
export const PARTS_ORDER: Parts[] = ['any', 'lecture', 'tutorial', 'practical']

/** The order the type chips and the rows follow. Unknown types come after these. */
export const TYPE_ORDER = ['core', 'elective', 'skill', 'open_elective', 'research', 'other']

export type View = {
  parity: Parity
  /** A programme id, or null for every programme. */
  programmeId: number | null
  query: string
  showInactive: boolean
  /** A course type key, or ALL. */
  type: string
  parts: Parts
}

function hintsOf(c: CourseLike): { [key: string]: unknown }[] {
  return c.programme_hints ?? []
}

/** Every programme the course is hinted for (in hint order, no repeats). */
export function programmesOf(c: CourseLike): number[] {
  const out: number[] = []
  for (const h of hintsOf(c)) {
    const id = h.programme_id
    if (typeof id === 'number' && id > 0 && !out.includes(id)) out.push(id)
  }
  return out
}

/** The first programme of the course, or null. */
export function programmeOf(c: CourseLike): number | null {
  return programmesOf(c)[0] ?? null
}

/** Every semester the course is hinted for (in hint order, no repeats). */
export function semestersOf(c: CourseLike): number[] {
  const out: number[] = []
  for (const h of hintsOf(c)) {
    const s = h.semester
    if (typeof s === 'number' && s > 0 && !out.includes(s)) out.push(s)
  }
  return out
}

/** The first hinted semester, or null. Used for sorting. */
export function semesterOf(c: CourseLike): number | null {
  return semestersOf(c)[0] ?? null
}

/** The Sem column: "1", "1/2", or a dash when no hint has a semester. */
export function semesterLabel(c: CourseLike): string {
  const sems = semestersOf(c)
  return sems.length > 0 ? sems.join('/') : '—'
}

/** A course shows if any hinted semester is of the chosen parity; one with no semester always shows. */
export function inParity(c: CourseLike, parity: Parity): boolean {
  if (parity === 'all') return true
  const sems = semestersOf(c)
  if (sems.length === 0) return true
  return sems.some((s) => (parity === 'odd' ? s % 2 === 1 : s % 2 === 0))
}

export function hasTutorial(c: CourseLike): boolean {
  return (c.default_tutorial_periods ?? 0) > 0
}

export function hasPractical(c: CourseLike): boolean {
  return (c.default_practical_periods ?? 0) > 0
}

export function matchesParts(c: CourseLike, parts: Parts): boolean {
  switch (parts) {
    case 'any':
      return true
    case 'tutorial':
      return hasTutorial(c)
    case 'practical':
      return hasPractical(c)
    case 'lecture':
      return (c.default_lecture_periods ?? 0) > 0 && !hasTutorial(c) && !hasPractical(c)
  }
}

function matchesQuery(c: CourseLike, query: string): boolean {
  const q = query.trim().toLowerCase()
  return !q || `${c.code ?? ''} ${c.name} ${c.short_name}`.toLowerCase().includes(q)
}

/** One (programme, semester) pair of a course: a programme hint. Null means the hint has none. */
export type HintPair = { programmeId: number | null; semester: number | null }

/** The (programme, semester) pairs of a course, one per hint, no repeats. No hints gives (null, null). */
export function pairsOf(c: CourseLike): HintPair[] {
  const out: HintPair[] = []
  for (const h of hintsOf(c)) {
    const p = typeof h.programme_id === 'number' && h.programme_id > 0 ? h.programme_id : null
    const s = typeof h.semester === 'number' && h.semester > 0 ? h.semester : null
    if (!out.some((o) => o.programmeId === p && o.semester === s))
      out.push({ programmeId: p, semester: s })
  }
  return out.length > 0 ? out : [{ programmeId: null, semester: null }]
}

/**
 * Whether ONE pair satisfies the programme choice (null = any programme) and the parity together.
 * A pair with no semester satisfies any parity. The Courses groups use this same test.
 */
export function pairMatches(pair: HintPair, parity: Parity, programmeId: number | null): boolean {
  if (programmeId !== null && pair.programmeId !== programmeId) return false
  if (parity === 'all' || pair.semester === null) return true
  return (parity === 'odd') === (pair.semester % 2 === 1)
}

/** A course matches when at least one of its hints satisfies the programme and the parity together. */
export function matchesProgrammeAndParity(
  c: CourseLike,
  parity: Parity,
  programmeId: number | null,
): boolean {
  return pairsOf(c).some((p) => pairMatches(p, parity, programmeId))
}

/** Everything except the type chip and the parts chip. */
function matchesBase(c: CourseLike, v: View): boolean {
  if (!v.showInactive && !c.is_active) return false
  if (!matchesProgrammeAndParity(c, v.parity, v.programmeId)) return false
  return matchesQuery(c, v.query)
}

export function filterCourses<T extends CourseLike>(courses: T[], v: View): T[] {
  return courses.filter(
    (c) => matchesBase(c, v) && (v.type === ALL || c.type === v.type) && matchesParts(c, v.parts),
  )
}

export type Counts = {
  /** Courses of each type, ignoring the type chip (but not the parts chip). */
  types: Record<string, number>
  /** All courses, ignoring the type chip. */
  allTypes: number
  /** Courses with each part, ignoring the parts chip (but not the type chip). */
  parts: Record<Parts, number>
}

export function countCourses(courses: CourseLike[], v: View): Counts {
  const types: Record<string, number> = {}
  const parts: Record<Parts, number> = { any: 0, lecture: 0, tutorial: 0, practical: 0 }
  let allTypes = 0
  for (const c of courses) {
    if (!matchesBase(c, v)) continue
    if (matchesParts(c, v.parts)) {
      types[c.type] = (types[c.type] ?? 0) + 1
      allTypes += 1
    }
    if (v.type === ALL || c.type === v.type) {
      for (const p of PARTS_ORDER) if (matchesParts(c, p)) parts[p] += 1
    }
  }
  return { types, allTypes, parts }
}

/**
 * The view with its type chip resolved: a chosen type with no courses in the current view counts as
 * All, and the counts (including the Parts chip counts) are computed with that resolved type.
 */
export function resolveView(
  courses: CourseLike[],
  v: View,
): { view: View; counts: Counts; chips: string[] } {
  const first = countCourses(courses, v)
  const chips = typeChips(first)
  if (v.type === ALL || chips.includes(v.type)) return { view: v, counts: first, chips }
  const view = { ...v, type: ALL }
  return { view, counts: countCourses(courses, view), chips }
}

/** The text of a type chip: the type's label, or "No type" when it has none. */
export function typeChipLabel(key: string, labels: Record<string, string>, none: string): string {
  return (labels[key] ?? key).trim() || none
}

/** The types to offer as chips: the known order first, then any other type, only those with courses. */
export function typeChips(counts: Counts): string[] {
  const present = Object.keys(counts.types).filter((k) => counts.types[k] > 0)
  const known = TYPE_ORDER.filter((k) => present.includes(k))
  const rest = present.filter((k) => !TYPE_ORDER.includes(k)).sort()
  return [...known, ...rest]
}

/** Where a type sits in the chip order (unknown types last). */
export function typeRank(type: string): number {
  const i = TYPE_ORDER.indexOf(type)
  return i === -1 ? TYPE_ORDER.length : i
}

/** Rows by programme, then semester (none last), then type, then code. */
export function sortCourses<T extends CourseLike>(
  courses: T[],
  programmeCode: (id: number) => string,
): T[] {
  const compare = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' }).compare
  const progKey = (c: CourseLike) => {
    const id = programmeOf(c)
    return id === null ? null : programmeCode(id) || String(id)
  }
  return [...courses].sort((a, b) => {
    const pa = progKey(a)
    const pb = progKey(b)
    if (pa !== pb) {
      if (pa === null) return 1
      if (pb === null) return -1
      return compare(pa, pb)
    }
    const sa = semesterOf(a)
    const sb = semesterOf(b)
    if (sa !== sb) {
      if (sa === null) return 1
      if (sb === null) return -1
      return sa - sb
    }
    return (
      typeRank(a.type) - typeRank(b.type) ||
      compare(a.code || '￿', b.code || '￿') ||
      compare(a.name, b.name)
    )
  })
}
