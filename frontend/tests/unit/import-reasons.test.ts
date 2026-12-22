/** Unit test: every reason count the Student choices preview can send has a label, so a badge never
 * shows a bare number. */
import { copy } from '@/lib/copy'

describe('the import summary labels', () => {
  it('has a plain label for each reason of a Student choices row that cannot be read', () => {
    for (const k of [
      'reason_blank_section',
      'reason_section_not_in_class',
      'reason_subject_not_recognised',
      'reason_free_text',
    ]) {
      expect(copy.imports.summary[k]).toBeTruthy()
    }
  })
  it('keeps the usual labels', () => {
    expect(copy.imports.summary.new).toBe('new')
    expect(copy.imports.summary.error).toBe('with problems')
  })
})
