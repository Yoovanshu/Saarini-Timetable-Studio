/**
 * Subjects for a class: the rows of the dialog and the pure rules around them (what a period box
 * shows, which rows are sent, what each row sends, local checks). No React here, so it is unit
 * tested. An existing subject can only change its three period numbers; it is sent only when one
 * changed, with its offering id and fingerprint. A blank box means "keep" for an existing subject
 * and "the course's own number" for a new one.
 * Depends on: features/master/api (types), features/offerings/plan-api (types), lib/copy.
 */
import type { Course } from '@/features/master/api'
import { copy } from '@/lib/copy'

import type { Plan, PlanRow, PlanRowIn } from './plan-api'

export type Kind = 'lecture' | 'tutorial' | 'practical'
export const KINDS: Kind[] = ['lecture', 'tutorial', 'practical']

/** The most periods a week the server accepts for one kind (its `le=20` on the plan routes). */
export const PERIOD_MAX = 20

export type NewCourse = { name: string; code: string; type: string; nums: Record<Kind, string> }
export type Row = {
  key: string
  /** existing and manual rows come from the plan; added is a course picked from the list. */
  state: 'existing' | 'manual' | 'suggested' | 'added' | 'new'
  plan?: PlanRow
  ticked: boolean
  courseId: number | null
  who: string
  /** What the user typed for a period box; undefined until it is changed. */
  edits: Partial<Record<Kind, string>>
  /** Practical groups chosen for a new subject; undefined until chosen (the default is two). */
  groups?: number
  fresh?: NewCourse
}

/** A practical is split into Group A and Group B unless the office chooses one group. */
export const DEFAULT_GROUPS = 2
export const GROUP_CHOICES = [2, 1] as const

/** A new subject (suggested, added or made here) can still choose its groups; a subject that is
 * already set up (or made by hand) cannot. */
export const isNewRow = (row: Row): boolean => row.state !== 'existing' && row.state !== 'manual'

/** The practical groups of a row: what was chosen, else what the plan holds, else two. For a
 * subject that is already set up this is what it has now (read only). */
export function groupsOf(row: Row): number {
  if (row.state === 'existing')
    return row.plan?.practical_groups ?? row.plan?.resolved.practical_groups ?? DEFAULT_GROUPS
  return row.groups ?? row.plan?.practical_groups ?? DEFAULT_GROUPS
}

/** The value of the two-choice select: "2" and "1" are the choices, any other number is kept as
 * an extra option so nothing is lost. */
export const groupsSelectValue = (n: number): string => String(n)

/** The options of the select for `n` groups: the two choices, then `n` when it is neither. */
export function groupsOptions(n: number): { value: string; label: string }[] {
  const out: { value: string; label: string }[] = GROUP_CHOICES.map((g) => ({
    value: String(g),
    label: copy.subjects.groupsLabel(g),
  }))
  if (!GROUP_CHOICES.some((g) => g === n))
    out.push({ value: String(n), label: copy.subjects.groupsLabel(n) })
  return out
}

/** Does this row have practical periods, as the box shows them? */
export function hasPractical(row: Row, course: Course | undefined): boolean {
  const n = toCount(shown(row, 'practical', course))
  return n !== null && n > 0
}

/** The class-wide control: set the groups of every new subject. Subjects that are already set up
 * and those made by hand are never touched. */
export function setNewRowsGroups(rows: Row[], groups: number): Row[] {
  return rows.map((r) => (isNewRow(r) ? { ...r, groups } : r))
}

/** What the class-wide control shows: the choice every new subject with practicals shares, else
 * null (they differ, or there are none). */
export function commonGroups(rows: Row[], courses: Map<number, Course>): number | null {
  const seen = new Set(
    rows.filter((r) => isNewRow(r) && hasPractical(r, courses.get(r.courseId ?? -1))).map(groupsOf),
  )
  return seen.size === 1 ? [...seen][0] : null
}

export const PLAN_FIELD: Record<
  Kind,
  'lecture_periods' | 'tutorial_periods' | 'practical_periods'
> = {
  lecture: 'lecture_periods',
  tutorial: 'tutorial_periods',
  practical: 'practical_periods',
}

export function initialRows(plan: Plan): Row[] {
  return plan.rows.map((p) => ({
    key: p.row_id,
    state: p.state as Row['state'],
    plan: p,
    ticked: p.state === 'existing' || p.state === 'manual',
    courseId: p.course_id,
    who: p.who || 'All',
    edits: {},
  }))
}

/** The number a period box shows: what was typed, else the course's own. */
export function shown(row: Row, kind: Kind, course: Course | undefined): string {
  if (row.fresh) return row.fresh.nums[kind]
  const typed = row.edits[kind]
  if (typed !== undefined) return typed
  if (row.plan) return String(row.plan.resolved[PLAN_FIELD[kind]])
  const own = course?.[`default_${kind}_periods` as const]
  return own == null ? '' : String(own)
}

/** Blank is null; a whole number from 0 to PERIOD_MAX is that number; anything else is NaN. */
export function toCount(v: string): number | null {
  const s = v.trim()
  if (s === '') return null
  if (!/^\d+$/.test(s)) return Number.NaN
  const n = Number(s)
  return n > PERIOD_MAX ? Number.NaN : n
}

export const isCount = (v: string) => !Number.isNaN(toCount(v))

/** Has the user changed this period of an existing subject? A blank box keeps the number. */
function periodChanged(row: Row, kind: Kind): boolean {
  const typed = row.edits[kind]
  if (typed === undefined || !row.plan) return false
  const n = toCount(typed)
  return n !== null && n !== row.plan.resolved[PLAN_FIELD[kind]]
}

export function existingChanged(row: Row): boolean {
  return row.state === 'existing' && KINDS.some((k) => periodChanged(row, k))
}

/** The rows a Check or Save sends: ticked rows, never manual ones, existing ones only if changed. */
export function rowsToSend(rows: Row[]): Row[] {
  return rows.filter(
    (r) => r.ticked && r.state !== 'manual' && (r.state !== 'existing' || existingChanged(r)),
  )
}

export function toRowIn(row: Row): PlanRowIn {
  const p = row.plan
  if (row.fresh) {
    const f = row.fresh
    return {
      new_course: {
        name: f.name.trim(),
        code: f.code.trim() || null,
        type: f.type,
        lecture_periods: toCount(f.nums.lecture),
        tutorial_periods: toCount(f.nums.tutorial),
        practical_periods: toCount(f.nums.practical),
      },
      who: row.who,
      practical_groups: groupsOf(row),
    }
  }
  if (row.state === 'existing' && p) {
    // Only the three periods can change. A null period keeps what the subject has now.
    const num = (k: Kind): number | null =>
      periodChanged(row, k) ? toCount(row.edits[k] ?? '') : null
    return {
      offering_id: p.offering_id,
      fingerprint: p.fingerprint ?? '',
      course_id: row.courseId,
      class_ids: p.class_ids,
      who: p.who || 'All',
      lecture_groups: p.lecture_groups,
      lecture_periods: num('lecture'),
      block_pattern: p.block_pattern,
      tutorial_periods: num('tutorial'),
      practical_periods: num('practical'),
      practical_groups: p.practical_groups,
      notes: p.notes,
    }
  }
  const num = (k: Kind): number | null =>
    row.edits[k] !== undefined ? toCount(row.edits[k] as string) : (p?.[PLAN_FIELD[k]] ?? null)
  // A new subject has nothing to lose: when "Who attends" changes, the drafted groups go.
  const same = p && row.who === (p.who || 'All')
  return {
    course_id: row.courseId,
    class_ids: p ? p.class_ids : null,
    who: row.who,
    lecture_groups: same ? p.lecture_groups : [],
    lecture_periods: num('lecture'),
    block_pattern: p?.block_pattern ?? '',
    tutorial_periods: num('tutorial'),
    practical_periods: num('practical'),
    practical_groups: groupsOf(row),
    notes: p?.notes ?? '',
  }
}

export type LocalErrors = { name?: string; periods: Partial<Record<Kind, string>> }

/** Period boxes must hold a whole number from 0 to PERIOD_MAX (or be blank). */
export function periodErrors(
  row: Row,
  courses: Map<number, Course>,
): Partial<Record<Kind, string>> {
  const out: Partial<Record<Kind, string>> = {}
  if (row.state === 'manual') return out
  for (const k of KINDS)
    if (!isCount(shown(row, k, courses.get(row.courseId ?? -1))))
      out[k] = copy.subjects.periodBad(copy.subjects[k])
  return out
}

/** Local checks that need no server. The name of a new course is only asked for after a Check. */
export function localErrors(
  rows: Row[],
  courses: Map<number, Course>,
  nameAsked: boolean,
): Record<string, LocalErrors> {
  const out: Record<string, LocalErrors> = {}
  for (const r of rowsToSend(rows)) {
    const periods = periodErrors(r, courses)
    const name = nameAsked && r.fresh && !r.fresh.name.trim() ? copy.common.required : undefined
    if (name || Object.keys(periods).length) out[r.key] = { name, periods }
  }
  return out
}

/** Has the user changed anything that a class switch would throw away? */
export function isDirty(rows: Row[], start: Row[]): boolean {
  if (rows.length !== start.length) return true
  return rows.some((r, i) => {
    const s = start[i]
    if (r.state === 'added' || r.state === 'new') return true
    if (r.key !== s.key || r.ticked !== s.ticked || r.who !== s.who || r.groups !== s.groups)
      return true
    return r.state === 'existing' ? existingChanged(r) : KINDS.some((k) => r.edits[k] !== undefined)
  })
}

/** "A", "A and B", "A, B and C". */
export function joinNames(names: string[]): string {
  if (names.length < 2) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}
