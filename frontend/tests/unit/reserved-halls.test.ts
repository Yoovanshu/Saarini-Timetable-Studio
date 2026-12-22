/** Unit test: the teacher form's "can teach in the extra-tutorial halls" tick appears only when
 * some hall is kept for extra tutorials (opt-in: other departments never see it). */
import { anyHallReserved } from '@/features/halls/reserved'

describe('anyHallReserved', () => {
  it('is false with no halls, with halls that are not reserved, or before halls load', () => {
    expect(anyHallReserved(undefined)).toBe(false)
    expect(anyHallReserved([])).toBe(false)
    expect(anyHallReserved([{ reserved_for_tutorials: false }, {}])).toBe(false)
  })
  it('is true as soon as one hall is kept for extra tutorials', () => {
    expect(
      anyHallReserved([{ reserved_for_tutorials: false }, { reserved_for_tutorials: true }]),
    ).toBe(true)
  })
})
