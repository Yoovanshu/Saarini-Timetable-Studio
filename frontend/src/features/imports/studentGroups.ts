/**
 * Student groups for a timetable: the address of the server route and the plain sentence that
 * sums up its answer. The sheet holds names, so nothing here keeps a student: the file is sent,
 * the Excel file comes back and is saved, and that is all. Depends on: lib/copy, lib/api.
 */
import { downloadForm } from '@/lib/api'
import { copy } from '@/lib/copy'

export function studentGroupsUrl(termId: number, versionId: number, cohortId?: number | null) {
  const q = new URLSearchParams({ version: String(versionId) })
  if (cohortId) q.set('cohort_id', String(cohortId))
  return `/api/terms/${termId}/student-groups?${q.toString()}`
}

export type CollegeSpelling = { name: string; n: number; how: string }

export type StudentGroupsCounts = {
  matched: number
  notMatched: number
  clashes: number
  unplacedStudents: number
  unplacedSessions: number
  replaced: number
  doc: number
  other: number
  unrecognised: number
  colleges: CollegeSpelling[]
}

function collegesFrom(h: Headers): CollegeSpelling[] {
  try {
    const raw = JSON.parse(decodeURIComponent(h.get('X-Colleges') ?? '[]')) as unknown
    if (!Array.isArray(raw)) return []
    return raw.map((r: unknown[]) => ({
      name: String(r[0]),
      n: Number(r[1]) || 0,
      how: String(r[2]),
    }))
  } catch {
    return []
  }
}

/** The counts the server puts in its reply headers (never a student; the colleges are named as the sheet spells them). */
export function countsFromHeaders(h: Headers): StudentGroupsCounts {
  const n = (k: string) => Number(h.get(k) ?? 0) || 0
  return {
    matched: n('X-Students-Matched'),
    notMatched: n('X-Students-Not-Matched'),
    clashes: n('X-Students-With-Clash'),
    unplacedStudents: n('X-Students-Unplaced'),
    unplacedSessions: n('X-Sessions-Unplaced'),
    replaced: n('X-Students-Replaced'),
    doc: n('X-Students-Doc'),
    other: n('X-Students-Other-College'),
    unrecognised: n('X-Students-Unrecognised-College'),
    colleges: collegesFrom(h),
  }
}

/** The result sentence: the counts, then a warning when the timetable is not fully placed. */
export function summarySentence(c: StudentGroupsCounts): string {
  const parts = [copy.studentGroups.done(c.matched, c.notMatched, c.clashes)]
  if (c.replaced > 0) parts.push(copy.studentGroups.replaced(c.replaced))
  if (c.unplacedStudents > 0)
    parts.push(copy.studentGroups.unplaced(c.unplacedStudents, c.unplacedSessions))
  return parts.join(' ')
}

/** Every college spelling read from the sheet with its verdict, so a wrong spelling can be fixed. */
export function collegesSentence(c: StudentGroupsCounts): string {
  const spellings = c.colleges.map((s) => copy.studentGroups.collegeSpelling(s.name, s.n, s.how))
  return [copy.studentGroups.colleges(c.doc, c.other, c.unrecognised), spellings.join('; ')]
    .filter(Boolean)
    .join(' ')
}

export async function makeStudentGroups(
  termId: number,
  versionId: number,
  cohortId: number | null,
  file: File,
): Promise<StudentGroupsCounts> {
  const form = new FormData()
  form.append('file', file)
  const headers = await downloadForm(studentGroupsUrl(termId, versionId, cohortId), form)
  return countsFromHeaders(headers)
}
