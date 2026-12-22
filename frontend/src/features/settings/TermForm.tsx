/**
 * Create or edit a term: the half-year (July-December or January-June), the year, the name and
 * the teaching days. The half-year sets the odd/even semesters and the start and end months.
 * Used by the setup wizard (step 3) and Settings > Term and teaching days.
 */
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import type { Term } from '@/lib/term-store'

import { HalfYearFields } from './HalfYearFields'
import { halfYearOf, parityOf } from './half-year'
import { useCreateTerm, useTermSuggestion, useUpdateTerm } from './useTermApi'

type Draft = {
  name: string
  start_month: number
  start_year: number
  end_month: number
  end_year: number
  teaching_days: number[]
  status: string
}

const WEEKDAYS = [0, 1, 2, 3, 4]
const SATURDAY = 5

export function TermForm({
  term,
  mode,
  onSaved,
}: {
  term: Term | null
  mode: 'wizard' | 'settings'
  onSaved?: (term: Term) => void
}) {
  const suggestion = useTermSuggestion()
  const create = useCreateTerm()
  const update = useUpdateTerm(term?.id ?? 0)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [nameError, setNameError] = useState('')

  useEffect(() => {
    if (term) {
      setDraft({
        name: term.name,
        start_month: term.start_month,
        start_year: term.start_year,
        end_month: term.end_month,
        end_year: term.end_year,
        teaching_days: term.teaching_days,
        status: term.status,
      })
    } else if (suggestion.data) {
      const s = suggestion.data
      setDraft({
        name: s.name,
        start_month: s.start_month,
        start_year: s.start_year,
        end_month: s.end_month,
        end_year: s.end_year,
        teaching_days: WEEKDAYS,
        status: 'planning',
      })
    }
  }, [term, suggestion.data])

  if (!draft) return null
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft({ ...draft, [k]: v })
  const toggleDay = (d: number, on: boolean) =>
    set(
      'teaching_days',
      on
        ? [...new Set([...draft.teaching_days, d])].sort()
        : draft.teaching_days.filter((x) => x !== d),
    )
  const busy = create.isPending || update.isPending

  const save = (e: React.FormEvent) => {
    e.preventDefault()
    if (!draft.name.trim()) return setNameError(copy.common.required)
    setNameError('')
    const body = {
      name: draft.name.trim(),
      parity: parityOf(halfYearOf(draft.start_month)),
      start_month: draft.start_month,
      start_year: draft.start_year,
      end_month: draft.end_month,
      end_year: draft.end_year,
      teaching_days: draft.teaching_days,
    }
    const done = (t: Term) => {
      if (mode === 'settings') toast.success(copy.common.saved)
      onSaved?.(t)
    }
    const fail = (err: unknown) => toast.error(errorMessage(err))
    if (term) {
      update.mutate(
        { rev: term.rev, ...body, status: draft.status as 'planning' | 'active' | 'archived' },
        { onSuccess: done, onError: fail },
      )
    } else {
      create.mutate(body, { onSuccess: done, onError: fail })
    }
  }

  return (
    <form onSubmit={save} className="flex max-w-2xl flex-col gap-6">
      <fieldset className="flex flex-col gap-6">
        <HalfYearFields value={draft} onChange={setDraft} nameError={nameError} />
        <fieldset className="flex flex-col gap-2">
          <legend className="text-sm font-medium text-fg">{copy.terms.teachingDays}</legend>
          <p className="text-[13px] text-fg-subtle">{copy.terms.teachingDaysHelp}</p>
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            {[...WEEKDAYS, SATURDAY].map((d) => (
              <div key={d} className="flex items-center gap-2">
                <Checkbox
                  id={`day-${d}`}
                  checked={draft.teaching_days.includes(d)}
                  onCheckedChange={(c) => toggleDay(d, c === true)}
                />
                <Label htmlFor={`day-${d}`} className="font-normal">
                  {copy.terms.days[d]}
                </Label>
              </div>
            ))}
          </div>
          {draft.teaching_days.length === 0 && (
            <p role="alert" className="text-[13px] text-clash-text">
              {copy.terms.teachingDaysHelp}
            </p>
          )}
        </fieldset>
        {term && mode === 'settings' && (
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium text-fg">{copy.terms.status}</legend>
            <Select value={draft.status} onValueChange={(v) => set('status', v)}>
              <SelectTrigger className="w-48" aria-label={copy.terms.status}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(copy.terms.statuses).map(([k, label]) => (
                  <SelectItem key={k} value={k}>
                    {label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </fieldset>
        )}
      </fieldset>
      <div>
        <Button type="submit" disabled={busy || draft.teaching_days.length === 0}>
          {busy
            ? copy.common.saving
            : mode === 'wizard'
              ? copy.setup.saveAndContinue
              : copy.common.save}
        </Button>
      </div>
    </form>
  )
}
