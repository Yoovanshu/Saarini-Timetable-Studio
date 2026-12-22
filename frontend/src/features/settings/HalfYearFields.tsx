/**
 * The term's master choice: July-December or January-June, the year it starts, and the name
 * (filled in from the two, still editable). Used by TermForm and the "New term" dialog.
 * Depends on: ./half-year, components/common/{ChipToggleGroup,Field}, components/ui/input.
 */
import { ChipToggleGroup } from '@/components/common/ChipToggleGroup'
import { Field } from '@/components/common/Field'
import { Input } from '@/components/ui/input'
import { copy } from '@/lib/copy'

import { type HalfYear, type HalfYearDraft, halfYearOf, pickHalfYear, pickYear } from './half-year'

export function HalfYearFields<T extends HalfYearDraft>({
  value,
  onChange,
  nameError,
}: {
  value: T
  onChange: (next: T) => void
  nameError?: string
}) {
  const half = halfYearOf(value.start_month)
  return (
    <>
      <div className="flex flex-col gap-1.5">
        <span className="mb-1.5 text-sm font-medium text-fg" aria-hidden>
          {copy.terms.halfYear}
        </span>
        <ChipToggleGroup
          ariaLabel={copy.terms.halfYear}
          options={[
            { value: 'jul-dec', label: copy.terms.julDec },
            { value: 'jan-jun', label: copy.terms.janJun },
          ]}
          value={[half]}
          // single choice: clicking the chosen one again keeps it
          onChange={(v) => {
            const next = v.find((x) => x !== half)
            if (next) onChange(pickHalfYear(value, next as HalfYear))
          }}
        />
        <p className="text-[13px] text-fg-subtle">{copy.terms.halfYearHelp}</p>
      </div>
      <Field label={copy.terms.year} help={copy.terms.yearHelp} className="w-32">
        <Input
          type="number"
          value={value.start_year}
          min={2000}
          max={2200}
          onChange={(e) => onChange(pickYear(value, Number(e.target.value)))}
        />
      </Field>
      <Field label={copy.terms.name} help={copy.terms.nameHelp} error={nameError}>
        <Input
          value={value.name}
          onChange={(e) => onChange({ ...value, name: e.target.value })}
          maxLength={120}
        />
      </Field>
    </>
  )
}
