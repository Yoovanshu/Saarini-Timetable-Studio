/** Unit test: the "Other colleges" column is hidden unless a row has a number or the link is
 * used (opt-in: a class with none never sees it), and pasted lines may carry the third number. */
import { act, renderHook } from '@testing-library/react'

import {
  canOfferOtherColleges,
  outsideFromCodes,
  outsideProblem,
  outsideToSend,
  parseComboLines,
  showOtherColleges,
  useOtherCollegesColumn,
} from '@/features/classes/otherColleges'

describe('showOtherColleges', () => {
  it('stays hidden while no row has a number and the link was not used', () => {
    expect(showOtherColleges([], false)).toBe(false)
    expect(
      showOtherColleges([{ outside: '' }, { outside: '0' }, {}, { outside: null }], false),
    ).toBe(false)
  })
  it('shows when some row has a number above 0, or when the link was ticked', () => {
    expect(showOtherColleges([{ outside: '' }, { outside: '9' }], false)).toBe(true)
    expect(showOtherColleges([{ outside: 3 }], false)).toBe(true)
    expect(showOtherColleges([], true)).toBe(true)
  })
})

describe('outsideToSend', () => {
  it('sends nothing (keeps what is stored) while the column is hidden', () => {
    expect(outsideToSend('', false)).toBeNull()
    expect(outsideToSend('5', false)).toBeNull()
  })
  it('sends a number once the column shows; blank is 0', () => {
    expect(outsideToSend('5', true)).toBe(5)
    expect(outsideToSend('', true)).toBe(0)
  })
})

describe('outsideProblem', () => {
  it('is empty for a blank, a fitting number, and says so for too many or a non-number', () => {
    expect(outsideProblem('20', '', 'no')).toBe('')
    expect(outsideProblem('20', '8', 'no')).toBe('')
    expect(outsideProblem('20', '21', 'no')).toBe('no')
    expect(outsideProblem('20', 'x', 'no')).toBe('no')
  })
})

describe('parseComboLines', () => {
  it('reads code and students, with an optional third number of other colleges', () => {
    expect(parseComboLines('BF3F5, 24\nAF3F4H3\t18\t6')).toEqual([
      { section: '', code: 'BF3F5', strength: '24', outside: '', track: '' },
      { section: '', code: 'AF3F4H3', strength: '18', outside: '6', track: '' },
    ])
  })
  it('still reads section, code, students and an optional track', () => {
    expect(parseComboLines('A, AF3F5, 12, Track 2')).toEqual([
      { section: 'A', code: 'AF3F5', strength: '12', outside: '', track: '2' },
    ])
    expect(parseComboLines('A\tAF3F5\t12\t2\t4')[0]).toMatchObject({ track: '2', outside: '4' })
  })
})

describe('useOtherCollegesColumn', () => {
  it('stays open once opened by a stored number, even when the last number is cleared', () => {
    const { result, rerender } = renderHook(({ rows }) => useOtherCollegesColumn(rows), {
      initialProps: { rows: [{ outside: '4' }, { outside: '' }] },
    })
    expect(result.current[0]).toBe(true)
    rerender({ rows: [{ outside: '' }, { outside: '' }] }) // the person cleared the last number
    expect(result.current[0]).toBe(true) // so Save sends 0, not "keep"
    expect(outsideToSend('', result.current[0])).toBe(0)
  })
  it('stays closed with no number, opens with the link, and then stays open', () => {
    const { result, rerender } = renderHook(({ rows }) => useOtherCollegesColumn(rows), {
      initialProps: { rows: [{ outside: '' }] },
    })
    expect(result.current[0]).toBe(false)
    act(() => result.current[1]())
    expect(result.current[0]).toBe(true)
    rerender({ rows: [{ outside: '' }] })
    expect(result.current[0]).toBe(true)
  })
})

describe('canOfferOtherColleges', () => {
  it('is for classes with codes or tracks or a number already, never a plain class', () => {
    expect(canOfferOtherColleges({ hasTracks: false, codeCount: 0, alreadyShown: false })).toBe(
      false,
    )
    expect(canOfferOtherColleges({ hasTracks: true, codeCount: 0, alreadyShown: false })).toBe(true)
    expect(canOfferOtherColleges({ hasTracks: false, codeCount: 3, alreadyShown: false })).toBe(
      true,
    )
    expect(canOfferOtherColleges({ hasTracks: false, codeCount: 0, alreadyShown: true })).toBe(true)
  })
})

describe('outsideFromCodes', () => {
  const codes = [
    { section_id: 1, outside_strength: 3 },
    { section_id: 1, outside_strength: 4 },
    { section_id: 2, outside_strength: 0 },
  ]
  it('adds up the codes of a section and is null for a section with none', () => {
    expect(outsideFromCodes(codes, 1)).toBe(7)
    expect(outsideFromCodes(codes, 2)).toBe(0)
    expect(outsideFromCodes(codes, 3)).toBeNull()
    expect(outsideFromCodes(codes, undefined)).toBeNull()
  })
})
