/**
 * Students of other colleges: they attend a class's lectures but have their tutorials and
 * practicals at their own college, so a class records how many of its students they are. The
 * "Other colleges" column is hidden until some row has a number or the person ticks the small link,
 * so a class with none never sees it. Also reads the pasted lines of the Combinations table
 * (code, students, of which other colleges). Pure apart from one small hook that keeps the column
 * open while it is being edited; depends on nothing of ours.
 */
import { useState } from 'react'

export type ParsedCombo = {
  section: string
  code: string
  strength: string
  outside: string
  track: string
}

const WHOLE = /^\d+$/

/** True when the column should show: some row already has a number above 0, or it was asked for. */
export function showOtherColleges(
  rows: { outside?: string | number | null }[],
  ticked: boolean,
): boolean {
  return ticked || rows.some((r) => Number(r.outside) > 0)
}

/**
 * Whether the column shows. Decided once, when the screen opens (a number above 0 is stored, or
 * the link was used) and kept after that, so clearing the last number does not hide the column
 * and Save really sets 0 (a hidden column sends nothing and would keep the old number).
 */
export function useOtherCollegesColumn(
  initialRows: { outside?: string | number | null }[],
): [boolean, () => void] {
  const [shown, setShown] = useState(() => showOtherColleges(initialRows, false))
  return [shown, () => setShown(true)]
}

/** The link that opens the column is only for classes that use student codes or tracks (M.Com
 * style) or already have a number; every other class keeps the screen it always had. */
export function canOfferOtherColleges(opts: {
  hasTracks: boolean
  codeCount: number
  alreadyShown: boolean
}): boolean {
  return opts.alreadyShown || opts.hasTracks || opts.codeCount > 0
}

/** A section's number of other colleges' students as its combination codes add it up, or null
 * when the section has no code (then its own number is the only one there is). */
export function outsideFromCodes(
  groups: { section_id: number | null; outside_strength?: number | null }[],
  sectionId: number | undefined,
): number | null {
  if (sectionId === undefined) return null
  const mine = groups.filter((g) => g.section_id === sectionId)
  return mine.length ? mine.reduce((a, g) => a + (g.outside_strength ?? 0), 0) : null
}

/** The number to send for a row: nothing (keep what is stored) while the column is hidden. */
export function outsideToSend(value: string, shown: boolean): number | null {
  if (!shown) return null
  return value.trim() ? Number(value) || 0 : 0
}

/** A plain sentence when the number cannot be right, else ''. */
export function outsideProblem(strength: string, outside: string, message: string): string {
  const o = outside.trim()
  if (!o) return ''
  if (!WHOLE.test(o)) return message
  return strength.trim() && WHOLE.test(strength.trim()) && Number(o) > Number(strength)
    ? message
    : ''
}

/**
 * One combination per line, separated by a tab or comma. Forms: `code, students`;
 * `code, students, other colleges` (the last two are whole numbers); `section, code, students`
 * with an optional track and an optional number of other colleges' students after it.
 */
export function parseComboLines(text: string): ParsedCombo[] {
  return text
    .replace(/\r/g, '')
    .split('\n')
    .map((l) => l.split(/\t|,/).map((c) => c.trim()))
    .filter((c) => c[0])
    .map((c): ParsedCombo => {
      if (c.length === 3 && WHOLE.test(c[1]) && WHOLE.test(c[2]))
        return { section: '', code: c[0], strength: c[1], outside: c[2], track: '' }
      if (c.length >= 3)
        return {
          section: c[0],
          code: c[1],
          strength: c[2],
          track: (c[3] ?? '').replace(/\D/g, ''),
          outside: c[4] ?? '',
        }
      return { section: '', code: c[0], strength: c[1] ?? '', outside: '', track: '' }
    })
}
