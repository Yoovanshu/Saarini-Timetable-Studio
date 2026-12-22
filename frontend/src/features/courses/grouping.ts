/**
 * Courses page grouping: courses by semester (master header), then programme (sub header).
 * A course shows once for each (programme, semester) pair of its hints, so a course hinted for two
 * programmes appears under both. Pure functions only (no React), so they are easy to test.
 * Depends on: features/courses/filters.
 */
import { type CourseLike, pairMatches, type Parity, pairsOf, typeRank } from './filters'

export type ProgrammeGroup<T> = {
  /** The programme id, or null for courses that have no programme. */
  programmeId: number | null
  courses: T[]
}

export type SemesterGroup<T> = {
  /** The semester number, or null for courses that have no semester ("Any semester"). */
  semester: number | null
  programmes: ProgrammeGroup<T>[]
}

/** Programmes in their own order: sort_order, then id. */
export function orderProgrammes<P extends { id: number; sort_order: number }>(
  programmes: P[],
): P[] {
  return [...programmes].sort((a, b) => a.sort_order - b.sort_order || a.id - b.id)
}

/** Rows inside one group: by type (the chip order), then code (none last), then name. */
export function sortInGroup<T extends CourseLike>(courses: T[]): T[] {
  const compare = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' }).compare
  return [...courses].sort(
    (a, b) =>
      typeRank(a.type) - typeRank(b.type) ||
      compare(a.code || '￿', b.code || '￿') ||
      compare(a.name, b.name),
  )
}

/**
 * Groups the courses by semester, then programme. Semesters run in order with "no semester" last;
 * programmes follow `programmesInOrder`, then any other programme id, then "no programme". Empty
 * groups are not returned. `semesterFilter` keeps only the semesters of that parity (a pair with no
 * semester always stays); `programmeId` keeps only that programme's pairs.
 */
export function groupCourses<T extends CourseLike>(
  courses: T[],
  programmesInOrder: { id: number }[],
  semesterFilter: Parity = 'all',
  programmeId: number | null = null,
): SemesterGroup<T>[] {
  const buckets = new Map<number | null, Map<number | null, T[]>>()
  for (const c of courses) {
    for (const pair of pairsOf(c)) {
      const { semester, programmeId: pid } = pair
      if (!pairMatches(pair, semesterFilter, programmeId)) continue
      const bySem = buckets.get(semester) ?? new Map<number | null, T[]>()
      const list = bySem.get(pid) ?? []
      list.push(c)
      bySem.set(pid, list)
      buckets.set(semester, bySem)
    }
  }
  const order = programmesInOrder.map((p) => p.id)
  const progRank = (id: number | null) =>
    id === null ? Infinity : order.includes(id) ? order.indexOf(id) : order.length + id
  return [...buckets.entries()]
    .sort(([a], [b]) => (a === null ? 1 : b === null ? -1 : a - b))
    .map(([semester, bySem]) => ({
      semester,
      programmes: [...bySem.entries()]
        .sort(([a], [b]) => progRank(a) - progRank(b))
        .map(([pid, list]) => ({ programmeId: pid, courses: sortInGroup(list) })),
    }))
}

/** How many different courses a semester group holds. */
export function semesterCourseCount<T extends { id: number }>(g: SemesterGroup<T>): number {
  return new Set(g.programmes.flatMap((p) => p.courses.map((c) => c.id))).size
}

/**
 * The ids of the courses that show in at least one expanded group. A semester header that is
 * collapsed hides all its programme groups; a programme header that is collapsed hides its table.
 * A course shown in two groups is visible while either group is expanded.
 */
export function visibleCourseIds<T extends { id: number }>(
  groups: SemesterGroup<T>[],
  collapsed: ReadonlySet<string>,
): Set<number> {
  const out = new Set<number>()
  for (const g of groups) {
    if (collapsed.has(semesterKey(g.semester))) continue
    for (const p of g.programmes) {
      if (collapsed.has(programmeKey(g.semester, p.programmeId))) continue
      for (const c of p.courses) out.add(c.id)
    }
  }
  return out
}

/** Only the ticks (by course id, as the table keeps them) of courses that are visible. */
export function pruneSelection(
  selection: Record<string, boolean>,
  visible: ReadonlySet<number>,
): Record<string, true> {
  const out: Record<string, true> = {}
  for (const [id, on] of Object.entries(selection))
    if (on && visible.has(Number(id))) out[id] = true
  return out
}

const ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII']

/** Semester 3 gives "III" (digits past XII). */
export function semesterRoman(semester: number): string {
  return ROMAN[semester - 1] ?? String(semester)
}

/** The year a semester falls in: semesters 1 and 2 are year 1, 3 and 4 are year 2. */
export function yearOfSemester(semester: number): number {
  return Math.ceil(semester / 2)
}

/** A stable key for a collapsible header. */
export const semesterKey = (semester: number | null) => `s${semester ?? 'any'}`
export const programmeKey = (semester: number | null, programmeId: number | null) =>
  `${semesterKey(semester)}-p${programmeId ?? 'none'}`
