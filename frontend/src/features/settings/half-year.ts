/**
 * The half-year is the one master choice for a term: July-December is the odd term (Semesters I
 * and III), January-June is the even term (II and IV). From it come the parity, the start and end
 * months and the suggested name. PURE (no React), unit-tested.
 */
export type HalfYear = 'jul-dec' | 'jan-jun'
export type Parity = 'odd' | 'even'

export type TermDates = {
  start_month: number
  start_year: number
  end_month: number
  end_year: number
}
export type HalfYearDraft = TermDates & { name: string }

/** The half-year a start month belongs to (July to December, or January to June). */
export const halfYearOf = (startMonth: number): HalfYear =>
  startMonth >= 7 ? 'jul-dec' : 'jan-jun'

export const parityOf = (half: HalfYear): Parity => (half === 'jul-dec' ? 'odd' : 'even')

/** The two standard half-years: both months in the same year. */
export function halfYearDates(half: HalfYear, year: number): TermDates {
  return half === 'jul-dec'
    ? { start_month: 7, start_year: year, end_month: 12, end_year: year }
    : { start_month: 1, start_year: year, end_month: 6, end_year: year }
}

/** The name filled in from the choice: "July-December 2026" / "January-June 2027". */
export const halfYearName = (half: HalfYear, year: number): string =>
  `${half === 'jul-dec' ? 'July-December' : 'January-June'} ${year}`

/** The name the form would have filled in for this draft's current choice. */
const autoName = (d: HalfYearDraft): string => halfYearName(halfYearOf(d.start_month), d.start_year)

/**
 * Choose a half-year: the months become the standard ones and the name follows, unless the name
 * was typed by hand (then it is left alone).
 */
export function pickHalfYear<T extends HalfYearDraft>(d: T, half: HalfYear): T {
  const dates = halfYearDates(half, d.start_year)
  const name = d.name === autoName(d) ? halfYearName(half, d.start_year) : d.name
  return { ...d, ...dates, name }
}

/**
 * Change the year the half-year starts in. Both years move together, so a stored term that runs
 * over New Year keeps its length; the name follows unless it was typed by hand.
 */
export function pickYear<T extends HalfYearDraft>(d: T, year: number): T {
  const end_year = year + (d.end_year - d.start_year)
  const name = d.name === autoName(d) ? halfYearName(halfYearOf(d.start_month), year) : d.name
  return { ...d, start_year: year, end_year, name }
}
