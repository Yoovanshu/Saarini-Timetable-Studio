/** Unit tests: the half-year master choice for a term (toggle -> months, parity, name). */
import {
  halfYearDates,
  halfYearName,
  halfYearOf,
  parityOf,
  pickHalfYear,
  pickYear,
} from '@/features/settings/half-year'

const julDec = {
  name: 'July-December 2026',
  start_month: 7,
  start_year: 2026,
  end_month: 12,
  end_year: 2026,
}

describe('half-year choice', () => {
  it('gives the parity and the standard months', () => {
    expect(parityOf('jul-dec')).toBe('odd')
    expect(parityOf('jan-jun')).toBe('even')
    expect(halfYearDates('jul-dec', 2026)).toEqual({
      start_month: 7,
      start_year: 2026,
      end_month: 12,
      end_year: 2026,
    })
    expect(halfYearDates('jan-jun', 2027)).toEqual({
      start_month: 1,
      start_year: 2027,
      end_month: 6,
      end_year: 2027,
    })
  })

  it('finds the half-year a start month belongs to', () => {
    expect([1, 5, 6].map(halfYearOf)).toEqual(['jan-jun', 'jan-jun', 'jan-jun'])
    expect([7, 8, 12].map(halfYearOf)).toEqual(['jul-dec', 'jul-dec', 'jul-dec'])
  })

  it('names the half-year', () => {
    expect(halfYearName('jul-dec', 2026)).toBe('July-December 2026')
    expect(halfYearName('jan-jun', 2027)).toBe('January-June 2027')
  })

  it('moves the months and the name together when the toggle changes', () => {
    expect(pickHalfYear(julDec, 'jan-jun')).toEqual({
      name: 'January-June 2026',
      start_month: 1,
      start_year: 2026,
      end_month: 6,
      end_year: 2026,
    })
  })

  it('keeps a name typed by hand', () => {
    const typed = { ...julDec, name: 'Autumn term' }
    expect(pickHalfYear(typed, 'jan-jun').name).toBe('Autumn term')
    expect(pickYear(typed, 2027).name).toBe('Autumn term')
  })

  it('moves the year and the name together', () => {
    const next = pickYear(julDec, 2027)
    expect(next.name).toBe('July-December 2027')
    expect([next.start_year, next.end_year]).toEqual([2027, 2027])
  })

  it('leaves stored months alone until the toggle changes (January-May term)', () => {
    const old = {
      name: 'January-May 2027',
      start_month: 1,
      start_year: 2027,
      end_month: 5,
      end_year: 2027,
    }
    expect(halfYearOf(old.start_month)).toBe('jan-jun')
    // changing only the year keeps the stored months
    expect(pickYear(old, 2028)).toMatchObject({ start_month: 1, end_month: 5, end_year: 2028 })
    // changing the toggle sets the standard months
    expect(pickHalfYear(old, 'jul-dec')).toMatchObject({ start_month: 7, end_month: 12 })
    expect(pickHalfYear(pickHalfYear(old, 'jul-dec'), 'jan-jun')).toMatchObject({
      start_month: 1,
      end_month: 6,
    })
  })

  it('keeps the length of a term that runs over New Year when the year changes', () => {
    const over = { name: 'x', start_month: 8, start_year: 2026, end_month: 1, end_year: 2027 }
    expect(pickYear(over, 2027)).toMatchObject({ start_year: 2027, end_year: 2028 })
  })
})
