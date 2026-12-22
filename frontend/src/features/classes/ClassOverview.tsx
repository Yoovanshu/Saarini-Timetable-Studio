/** Class overview: total students (single section) or the sections table. */
import { Plus, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Field } from '@/components/common/Field'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { type CohortDetail, useCohortMutations } from './api'
import { ClassStructure } from './ClassStructure'
import {
  canOfferOtherColleges,
  outsideFromCodes,
  outsideProblem,
  outsideToSend,
  useOtherCollegesColumn,
} from './otherColleges'

type Row = { id?: number; name: string; strength: string; outside: string }

export function ClassOverview({ cohort }: { cohort: CohortDetail }) {
  const m = useCohortMutations(cohort.id)
  const visible = cohort.sections.filter((s) => !s.is_hidden)
  const [rows, setRows] = useState<Row[]>(
    visible.map((s) => ({
      id: s.id,
      name: s.name,
      strength: String(s.strength),
      outside: s.outside_strength ? String(s.outside_strength) : '',
    })),
  )
  // hidden unless a section already has other colleges' students, or the link is used; once shown
  // it stays while editing (clearing the last number must really set 0)
  const [showOutside, openOutside] = useOtherCollegesColumn(rows)
  // a section that has combination codes: its number is the codes' total, shown and not typed
  const codes = cohort.group_sets.find((g) => g.kind === 'combinations')?.groups ?? []
  const computed = (r: Row) => outsideFromCodes(codes, r.id)
  const hasTracks = !!(cohort.track_rules as { tracks?: object } | null)?.tracks
  const tooMany = (r: Row) =>
    computed(r) === null
      ? outsideProblem(r.strength, r.outside, copy.classes.otherCollegesTooMany)
      : ''
  const [strength, setStrength] = useState(String(cohort.strength))
  const invalid = rows.some(
    (r) => !r.name.trim() || !/^\d+$/.test(r.strength.trim()) || tooMany(r) !== '',
  )
  const save = () => {
    const done = {
      onSuccess: () => toast.success(copy.common.saved),
      onError: (e: unknown) => toast.error(errorMessage(e)),
    }
    if (rows.length === 0) {
      if (visible.length) m.sections.mutate({ sections: [] }, done)
      if (Number(strength) !== cohort.strength)
        m.update.mutate({ rev: cohort.rev, strength: Number(strength) }, done)
      return
    }
    m.sections.mutate(
      {
        sections: rows.map((r) => ({
          id: r.id ?? null,
          name: r.name.trim(),
          strength: Number(r.strength),
          // a section that follows its codes sends nothing: the codes are the number
          outside_strength: computed(r) === null ? outsideToSend(r.outside, showOutside) : null,
        })),
      },
      done,
    )
  }
  return (
    <div className="flex flex-col gap-5">
      <p className="text-fg-muted">{copy.classes.unitCount(cohort.unit_count)}</p>
      {rows.length === 0 && (
        <Field label={copy.classes.strength} help={copy.classes.strengthHelp}>
          <Input
            inputMode="numeric"
            className="w-32 tabular"
            value={strength}
            onChange={(e) => setStrength(e.target.value)}
          />
        </Field>
      )}
      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium">{copy.classes.sections}</legend>
        <p className="text-[13px] text-fg-subtle">{copy.classes.sectionsHelp}</p>
        {rows.length > 0 &&
          !showOutside &&
          canOfferOtherColleges({
            hasTracks,
            codeCount: cohort.combination_count,
            alreadyShown: false,
          }) && (
            <Button
              type="button"
              variant="link"
              size="sm"
              className="self-start"
              onClick={openOutside}
            >
              {copy.classes.otherCollegesLink}
            </Button>
          )}
        {rows.map((r, i) => (
          <div key={i} className="flex items-center gap-2">
            <Input
              className="w-24"
              value={r.name}
              aria-label={`${copy.classes.sectionName} ${i + 1}`}
              onChange={(e) =>
                setRows(rows.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))
              }
            />
            <Input
              className="w-28 tabular"
              inputMode="numeric"
              value={r.strength}
              aria-label={`${copy.classes.strength} ${i + 1}`}
              onChange={(e) =>
                setRows(rows.map((x, j) => (j === i ? { ...x, strength: e.target.value } : x)))
              }
            />
            <span className="text-[13px] text-fg-subtle">
              {copy.classes.strength.toLowerCase()}
            </span>
            {showOutside && (
              <>
                <Input
                  className="w-24 tabular"
                  inputMode="numeric"
                  value={computed(r) === null ? r.outside : String(computed(r))}
                  readOnly={computed(r) !== null}
                  aria-invalid={tooMany(r) ? true : undefined}
                  title={
                    computed(r) === null
                      ? copy.classes.otherCollegesHelp
                      : copy.classes.otherCollegesFromCodes
                  }
                  aria-label={`${copy.classes.otherColleges} ${i + 1}`}
                  onChange={(e) =>
                    setRows(rows.map((x, j) => (j === i ? { ...x, outside: e.target.value } : x)))
                  }
                />
                <span className="text-[13px] text-fg-subtle" title={copy.classes.otherCollegesHelp}>
                  {copy.classes.otherColleges.toLowerCase()}
                </span>
                {tooMany(r) && <span className="text-xs text-clash-text">{tooMany(r)}</span>}
              </>
            )}
            <Button
              type="button"
              variant="subtle"
              size="icon-sm"
              aria-label={`${copy.common.remove} ${r.name}`}
              onClick={() => setRows(rows.filter((_, j) => j !== i))}
            >
              <X />
            </Button>
          </div>
        ))}
        {showOutside && rows.some((r) => computed(r) !== null) && (
          <p className="text-[13px] text-fg-subtle">{copy.classes.otherCollegesFromCodes}</p>
        )}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="self-start"
          onClick={() =>
            setRows([
              ...rows,
              { name: String.fromCharCode(65 + rows.length), strength: '', outside: '' },
            ])
          }
        >
          <Plus />
          {copy.classes.addSection}
        </Button>
      </fieldset>
      <Button className="self-start" disabled={invalid || m.sections.isPending} onClick={save}>
        {copy.common.save}
      </Button>
      {/* M.Com style settings: closed unless this class already uses them, so MBA classes stay simple */}
      <details
        open={
          !!cohort.track_rules || !!cohort.lectures_with || (cohort.tutorial_halls ?? []).length > 0
        }
      >
        <summary className="cursor-pointer text-sm font-medium text-primary-text">
          {copy.classes.structure.title}
        </summary>
        <div className="mt-3">
          <ClassStructure key={`structure-${cohort.rev}`} cohort={cohort} />
        </div>
      </details>
    </div>
  )
}
