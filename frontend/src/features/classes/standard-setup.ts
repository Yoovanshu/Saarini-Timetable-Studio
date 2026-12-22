/** Pure wording helpers for "Set up this term": Roman semester numerals, the parity sentence and
 * the student split. Depends on: lib/copy. */
import { copy } from '@/lib/copy'

const ROMAN: [number, string][] = [
  [10, 'X'],
  [9, 'IX'],
  [5, 'V'],
  [4, 'IV'],
  [1, 'I'],
]

/** 3 -> "III". Anything that is not a whole number from 1 to 39 is shown as plain digits. */
export function roman(n: number): string {
  if (!Number.isInteger(n) || n < 1 || n > 39) return String(n)
  let out = ''
  let rest = n
  for (const [value, letters] of ROMAN) {
    while (rest >= value) {
      out += letters
      rest -= value
    }
  }
  return out
}

/** [1, 3] -> "I and III"; [1, 2, 3] -> "I, II and III". */
export function semesterList(semesters: number[]): string {
  const names = semesters.map(roman)
  if (names.length <= 1) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

/** "This is an odd term: Semesters I and III." */
export function paritySentence(parity: 'odd' | 'even', semesters: number[]): string {
  const sems = semesterList(semesters)
  return parity === 'odd'
    ? copy.classes.standardSetup.introOdd(sems)
    : copy.classes.standardSetup.introEven(sems)
}

/** Total students, with the section split when there are several: "400" or "400 (134 + 133 + 133)". */
export function studentSplit(strength: number, sections: { strength: number }[]): string {
  if (sections.length < 2) return String(strength)
  return `${strength} (${sections.map((s) => s.strength).join(' + ')})`
}

/** The warning after a commit that left some programmes out: up to three of them, in plain words. */
export function skippedMessage(skipped: { programme_name: string; reason: string }[]): string {
  const t = copy.classes.standardSetup
  return t.leftOut(
    skipped.length,
    skipped.slice(0, 3).map((s) => t.skipped(s.programme_name, s.reason)),
  )
}

/** One plain line per programme whose standard rules were added (or already there); none when empty. */
export function ruleLines(
  rules: { programme_name: string; summary: string }[] | undefined,
): string[] {
  return (rules ?? []).map((r) => copy.classes.standardSetup.ruleLine(r.programme_name, r.summary))
}
