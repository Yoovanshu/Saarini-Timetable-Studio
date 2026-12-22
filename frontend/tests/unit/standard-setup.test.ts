/** Unit tests for the wording helpers of "Set up this term". */
import {
  paritySentence,
  roman,
  semesterList,
  skippedMessage,
  studentSplit,
} from '@/features/classes/standard-setup'

describe('roman numerals', () => {
  it('writes semester numbers', () => {
    expect([1, 2, 3, 4, 5, 6, 8, 9, 10].map(roman)).toEqual([
      'I',
      'II',
      'III',
      'IV',
      'V',
      'VI',
      'VIII',
      'IX',
      'X',
    ])
  })
  it('falls back to digits outside the range', () => {
    expect(roman(0)).toBe('0')
    expect(roman(2.5)).toBe('2.5')
    expect(roman(40)).toBe('40')
  })
})

describe('parity sentence', () => {
  it('names the semesters of an odd and an even term', () => {
    expect(semesterList([1, 3])).toBe('I and III')
    expect(semesterList([1, 2, 3])).toBe('I, II and III')
    expect(paritySentence('odd', [1, 3])).toBe('This is an odd term: Semesters I and III.')
    expect(paritySentence('even', [2, 4])).toBe('This is an even term: Semesters II and IV.')
  })
})

describe('student split', () => {
  it('shows only the total without sections or with one', () => {
    expect(studentSplit(120, [])).toBe('120')
    expect(studentSplit(120, [{ strength: 120 }])).toBe('120')
  })
  it('shows the section split with several sections', () => {
    expect(studentSplit(400, [{ strength: 134 }, { strength: 133 }, { strength: 133 }])).toBe(
      '400 (134 + 133 + 133)',
    )
  })
})

describe('skipped message', () => {
  const sk = (n: number) =>
    Array.from({ length: n }, (_, i) => ({ programme_name: `P${i + 1}`, reason: 'no courses' }))
  it('names one thing in the singular', () => {
    expect(skippedMessage(sk(1))).toBe('1 thing was left out: P1: no courses')
  })
  it('lists up to three and counts the rest', () => {
    expect(skippedMessage(sk(3))).toBe(
      '3 things were left out: P1: no courses; P2: no courses; P3: no courses',
    )
    expect(skippedMessage(sk(5))).toBe(
      '5 things were left out: P1: no courses; P2: no courses; P3: no courses; and 2 more',
    )
  })
})
