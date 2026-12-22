/** A labelled form field with help text and an error message (linked for screen readers). */
import { type ReactElement, cloneElement, createContext, useId } from 'react'

import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'

/** Lets controls that are not the direct child (e.g. a Select's trigger) pick up the label. */
export const FieldContext = createContext<{
  id: string
  describedBy?: string
  invalid?: boolean
} | null>(null)

export function Field({
  label,
  help,
  error,
  optional,
  children,
  className,
}: {
  label: string
  help?: string
  error?: string
  optional?: boolean
  children: ReactElement<Record<string, unknown>>
  className?: string
}) {
  const id = useId()
  const helpId = `${id}-help`
  const errorId = `${id}-error`
  const describedBy = [help ? helpId : null, error ? errorId : null].filter(Boolean).join(' ')
  const controlId = (children.props.id as string | undefined) ?? id
  const control = cloneElement(children, {
    id: controlId,
    'aria-invalid': error ? true : undefined,
    'aria-describedby': describedBy || undefined,
  })
  return (
    <div className={cn('flex flex-col gap-1.5', className)}>
      <Label htmlFor={controlId} className="text-fg">
        {label}
        {optional && <span className="font-normal text-fg-subtle"> (optional)</span>}
      </Label>
      <FieldContext.Provider
        value={{ id: controlId, describedBy: describedBy || undefined, invalid: !!error }}
      >
        {control}
      </FieldContext.Provider>
      {help && !error && (
        <p id={helpId} className="text-[13px] text-fg-subtle">
          {help}
        </p>
      )}
      {error && (
        <p id={errorId} role="alert" className="text-[13px] text-clash-text">
          {error}
        </p>
      )}
    </div>
  )
}
