/** Unit test: the Field wrapper links a label, help text and error message to its control. */
import { render, screen } from '@testing-library/react'

import { Field } from '@/components/common/Field'
import { Input } from '@/components/ui/input'

describe('Field', () => {
  it('links label, help and error to the control', () => {
    render(
      <Field label="Seats" help="Whole number" error="This is required.">
        <Input />
      </Field>,
    )
    const input = screen.getByLabelText('Seats')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent('This is required.')
    expect(input.getAttribute('aria-describedby')).toContain('error')
  })
})
