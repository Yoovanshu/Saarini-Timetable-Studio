/**
 * Electives of a class: the options (key + course), the combinations table (paste from Excel,
 * check codes, save) and "count from a student-choice sheet".
 * Depends on: features/classes/api, features/master/api (courses), components/common.
 */
import { AlertTriangle, ClipboardPaste, Plus, Users, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Combobox } from '@/components/common/Combobox'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { BulkButtons } from '@/features/imports/BulkButtons'
import { useCourses, useSaveCourse } from '@/features/master/api'
import { ApiError, type Schemas } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

import { checkCombos, type CohortDetail, useCohortMutations } from './api'
import { optionsSignature } from './elective-offers'
import { ElectiveOffersDialog } from './ElectiveOffersDialog'
import {
  canOfferOtherColleges,
  outsideProblem,
  outsideToSend,
  parseComboLines,
  useOtherCollegesColumn,
} from './otherColleges'

type Opt = { id?: number; key: string; course_id: number | null; enrolled: string }
type Combo = {
  section: string
  code: string
  strength: string
  outside: string // of the students, from other colleges (lectures only); '' means none
  electives: string[]
  track: string // '' means worked out from the electives and the section
  error?: string
}

function OptionsEditor({ cohort }: { cohort: CohortDetail }) {
  const m = useCohortMutations(cohort.id)
  const courses = useCourses()
  const saveCourse = useSaveCourse()
  const [rows, setRows] = useState<Opt[]>(
    cohort.options.map((o) => ({
      id: o.id,
      key: o.key,
      course_id: o.course_id,
      enrolled: o.enrolled == null ? '' : String(o.enrolled),
    })),
  )
  // subject totals are for classes with tracks (M.Com style), or ones that already have them
  const showTotals =
    !!(cohort.track_rules as { tracks?: object } | null)?.tracks ||
    cohort.options.some((o) => o.enrolled != null)
  // students in the codes that take each elective, beside the subject total
  const listed = (key: string) =>
    (cohort.group_sets.find((g) => g.kind === 'combinations')?.groups ?? [])
      .filter((g) => g.electives.includes(key))
      .reduce((a, g) => a + (g.strength ?? 0), 0)
  const options = (courses.data ?? []).map((c) => ({
    value: String(c.id),
    label: c.code ? `${c.code} ${c.name}` : c.name,
  }))
  return (
    <section aria-label={copy.classes.tabs.electives} className="flex flex-col gap-2">
      <p className="text-fg-muted">{copy.classes.electivesIntro}</p>
      <fieldset className="flex flex-col gap-2">
        {rows.map((r, i) => (
          <div key={i} className="flex items-center gap-2">
            <Input
              className="w-20"
              value={r.key}
              aria-label={`${copy.classes.optionKey} ${i + 1}`}
              onChange={(e) =>
                setRows(rows.map((x, j) => (j === i ? { ...x, key: e.target.value } : x)))
              }
            />
            <div className="w-96">
              <Combobox
                options={options}
                value={r.course_id ? String(r.course_id) : null}
                ariaLabel={`${copy.classes.optionCourse} ${i + 1}`}
                onChange={(v) =>
                  setRows(
                    rows.map((x, j) => (j === i ? { ...x, course_id: v ? Number(v) : null } : x)),
                  )
                }
                onCreate={(text) =>
                  saveCourse.mutate(
                    { body: { name: text, type: 'elective' } },
                    {
                      onSuccess: (c) =>
                        setRows(
                          rows.map((x, j) =>
                            j === i ? { ...x, course_id: (c as { id: number }).id } : x,
                          ),
                        ),
                      onError: (e) => toast.error(errorMessage(e)),
                    },
                  )
                }
              />
            </div>
            {showTotals && (
              <Input
                className="w-24"
                inputMode="numeric"
                placeholder={copy.classes.optionEnrolled}
                value={r.enrolled}
                aria-label={`${copy.classes.optionEnrolled} ${i + 1}`}
                onChange={(e) =>
                  setRows(rows.map((x, j) => (j === i ? { ...x, enrolled: e.target.value } : x)))
                }
              />
            )}
            {showTotals && listed(r.key) > 0 && (
              <span className="text-[13px] text-fg-subtle tabular">
                {copy.classes.optionListed(listed(r.key))}
              </span>
            )}
            <Button
              type="button"
              variant="subtle"
              size="icon-sm"
              aria-label={`${copy.common.remove} ${r.key}`}
              onClick={() => setRows(rows.filter((_, j) => j !== i))}
            >
              <X />
            </Button>
          </div>
        ))}
        <div className="flex gap-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setRows([...rows, { key: '', course_id: null, enrolled: '' }])}
          >
            <Plus />
            {copy.classes.addOption}
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={rows.some((r) => !r.key.trim() || !r.course_id) || m.options.isPending}
            onClick={() =>
              m.options.mutate(
                {
                  options: rows.map((r) => ({
                    id: r.id ?? null,
                    key: r.key.trim(),
                    course_id: r.course_id as number,
                    label: '',
                    enrolled: r.enrolled.trim() ? Number(r.enrolled) : null,
                  })),
                },
                {
                  onSuccess: () => toast.success(copy.common.saved),
                  onError: (e) => toast.error(errorMessage(e)),
                },
              )
            }
          >
            {copy.common.save}
          </Button>
        </div>
      </fieldset>
    </section>
  )
}

function CombinationsEditor({ cohort }: { cohort: CohortDetail }) {
  const m = useCohortMutations(cohort.id)
  const set = cohort.group_sets.find((g) => g.kind === 'combinations')
  const secName = (id: number | null) => cohort.sections.find((s) => s.id === id)?.name ?? ''
  const [rows, setRows] = useState<Combo[]>(
    (set?.groups ?? []).map((g) => ({
      section: secName(g.section_id),
      code: g.name,
      strength: g.strength == null ? '' : String(g.strength),
      outside: g.outside_strength ? String(g.outside_strength) : '',
      electives: g.electives,
      track: g.track ? g.track.replace(/^T/i, '') : '',
    })),
  )
  // hidden unless some code already has other colleges' students, or the link below is used; once
  // shown it stays while the numbers are edited (clearing the last one must really set 0)
  const [showOutside, openOutside] = useOtherCollegesColumn(rows)
  const tracked = !!(cohort.track_rules as { tracks?: object } | null)?.tracks // tracks only matter for classes that have them
  const [warnings, setWarnings] = useState<string[]>([])
  const [pasteOpen, setPasteOpen] = useState(false)
  const [pasted, setPasted] = useState('')
  const body = (): Schemas['ComboRow'][] =>
    rows.map((r) => ({
      section: r.section,
      code: r.code,
      electives: [],
      strength: r.strength.trim() ? Number(r.strength) : null,
      outside: outsideToSend(r.outside, showOutside),
      track: r.track ? `T${r.track}` : null,
    }))
  const applyCheck = (res: Schemas['ComboCheckOut']) => {
    setRows(
      rows.map((r, i) => ({
        ...r,
        section: res.rows[i]?.section || r.section,
        electives: res.rows[i]?.electives ?? r.electives,
        track: res.rows[i]?.track ? res.rows[i].track!.replace(/^T/i, '') : r.track,
        error: res.rows[i]?.error || undefined,
      })),
    )
    setWarnings(res.warnings)
  }
  const check = () =>
    void checkCombos(cohort.id, body())
      .then(applyCheck)
      .catch((e) => toast.error(errorMessage(e)))
  const save = () =>
    m.saveCombos.mutate(
      { rows: body() },
      {
        onSuccess: (res) => {
          applyCheck(res)
          toast.success(copy.common.saved)
        },
        onError: (e) => {
          if (e instanceof ApiError && Object.keys(e.fields).length)
            void checkCombos(cohort.id, body()).then(applyCheck)
          toast.error(errorMessage(e))
        },
      },
    )
  const total = rows.reduce((a, r) => a + (Number(r.strength) || 0), 0)
  return (
    <section aria-label={copy.classes.combinationsTitle} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="flex-1 font-medium text-ink">
          {copy.classes.combinationsTitle}{' '}
          <span className="font-normal text-fg-subtle">
            ({rows.length}, {copy.classes.students(total)})
          </span>
        </h3>
        {!showOutside &&
          canOfferOtherColleges({
            hasTracks: tracked,
            codeCount: cohort.combination_count,
            alreadyShown: false,
          }) && (
            <Button variant="link" size="sm" onClick={openOutside}>
              {copy.classes.otherCollegesLink}
            </Button>
          )}
        <Button variant="outline" size="sm" onClick={() => setPasteOpen(true)}>
          <ClipboardPaste />
          {copy.classes.pasteCombos}
        </Button>
      </div>
      <p className="text-[13px] text-fg-muted">{copy.classes.combinationsIntro}</p>
      {warnings.map((w) => (
        <p
          key={w}
          className="flex items-center gap-2 rounded-md bg-warning-tint px-3 py-1.5 text-[13px] text-warning-text"
        >
          <AlertTriangle className="size-4" aria-hidden />
          {w}
        </p>
      ))}
      <div className="max-h-96 overflow-auto rounded-md border border-border">
        <table className="w-full text-sm tabular">
          <thead className="sticky top-0 bg-surface">
            <tr className="border-b border-border-strong text-left text-fg-muted">
              <th className="px-2 py-1.5 font-medium">{copy.classes.comboSection}</th>
              <th className="px-2 py-1.5 font-medium">{copy.classes.comboCode}</th>
              <th className="px-2 py-1.5 font-medium">{copy.classes.comboElectives}</th>
              <th className="px-2 py-1.5 font-medium">{copy.classes.comboStrength}</th>
              {showOutside && (
                <th className="px-2 py-1.5 font-medium" title={copy.classes.otherCollegesHelp}>
                  {copy.classes.otherColleges}
                </th>
              )}
              {tracked && <th className="px-2 py-1.5 font-medium">{copy.classes.comboTrack}</th>}
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="border-b border-border align-top">
                <td className="px-2 py-1">
                  <Input
                    className="h-8 w-16"
                    value={r.section}
                    aria-label={`${copy.classes.comboSection} ${i + 1}`}
                    onChange={(e) =>
                      setRows(rows.map((x, j) => (j === i ? { ...x, section: e.target.value } : x)))
                    }
                  />
                </td>
                <td className="px-2 py-1">
                  <Input
                    className={cn('h-8 w-36', r.error && 'border-clash')}
                    value={r.code}
                    aria-label={`${copy.classes.comboCode} ${i + 1}`}
                    aria-invalid={r.error ? true : undefined}
                    onChange={(e) =>
                      setRows(
                        rows.map((x, j) =>
                          j === i ? { ...x, code: e.target.value, error: undefined } : x,
                        ),
                      )
                    }
                  />
                  {r.error && <p className="mt-1 max-w-72 text-xs text-clash-text">{r.error}</p>}
                </td>
                <td className="px-2 py-2 text-fg-muted">{r.electives.join(', ')}</td>
                <td className="px-2 py-1">
                  <Input
                    className="h-8 w-20"
                    inputMode="numeric"
                    value={r.strength}
                    aria-label={`${copy.classes.comboStrength} ${i + 1}`}
                    onChange={(e) =>
                      setRows(
                        rows.map((x, j) => (j === i ? { ...x, strength: e.target.value } : x)),
                      )
                    }
                  />
                </td>
                {showOutside && (
                  <td className="px-2 py-1">
                    <Input
                      className="h-8 w-20"
                      inputMode="numeric"
                      value={r.outside}
                      title={copy.classes.otherCollegesHelp}
                      aria-label={`${copy.classes.otherColleges} ${i + 1}`}
                      aria-invalid={
                        outsideProblem(r.strength, r.outside, copy.classes.otherCollegesTooMany)
                          ? true
                          : undefined
                      }
                      onChange={(e) =>
                        setRows(
                          rows.map((x, j) => (j === i ? { ...x, outside: e.target.value } : x)),
                        )
                      }
                    />
                    {outsideProblem(r.strength, r.outside, copy.classes.otherCollegesTooMany) && (
                      <p className="mt-1 max-w-40 text-xs text-clash-text">
                        {copy.classes.otherCollegesTooMany}
                      </p>
                    )}
                  </td>
                )}
                {tracked && (
                  <td className="px-2 py-1">
                    <select
                      className="h-8 rounded-sm border border-input bg-transparent px-1 text-sm"
                      value={r.track}
                      aria-label={`${copy.classes.comboTrack} ${i + 1}`}
                      onChange={(e) =>
                        setRows(rows.map((x, j) => (j === i ? { ...x, track: e.target.value } : x)))
                      }
                    >
                      <option value="">{copy.classes.trackAuto}</option>
                      {['1', '2', '3'].map((n) => (
                        <option key={n} value={n}>
                          {copy.classes.trackOption(n)}
                        </option>
                      ))}
                    </select>
                  </td>
                )}
                <td className="px-2 py-1">
                  <Button
                    variant="subtle"
                    size="icon-sm"
                    aria-label={`${copy.common.remove} ${r.code}`}
                    onClick={() => setRows(rows.filter((_, j) => j !== i))}
                  >
                    <X />
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="ghost"
          size="sm"
          onClick={() =>
            setRows([
              ...rows,
              { section: '', code: '', strength: '', outside: '', electives: [], track: '' },
            ])
          }
        >
          <Plus />
          {copy.classes.addCombo}
        </Button>
        <Button variant="outline" size="sm" onClick={check}>
          {copy.classes.checkCombos}
        </Button>
        <Button size="sm" disabled={m.saveCombos.isPending} onClick={save}>
          {copy.common.save}
        </Button>
      </div>
      <Dialog open={pasteOpen} onOpenChange={setPasteOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{copy.classes.pasteCombos}</DialogTitle>
            <DialogDescription>{copy.classes.pasteCombosHelp}</DialogDescription>
          </DialogHeader>
          <Textarea
            rows={10}
            className="font-mono text-xs"
            value={pasted}
            aria-label={copy.classes.pasteCombos}
            onChange={(e) => setPasted(e.target.value)}
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setPasteOpen(false)}>
              {copy.common.cancel}
            </Button>
            <Button
              disabled={!pasted.trim()}
              onClick={() => {
                const next = parseComboLines(pasted)
                const shown = showOutside || next.some((r) => Number(r.outside) > 0)
                if (shown) openOutside()
                setRows(next.map((r) => ({ ...r, electives: [] })))
                setPasteOpen(false)
                void checkCombos(
                  cohort.id,
                  next.map((r) => ({
                    section: r.section,
                    code: r.code,
                    electives: [],
                    strength: Number(r.strength) || null,
                    outside: outsideToSend(r.outside, shown),
                    track: r.track ? `T${r.track}` : null,
                  })),
                ).then((res) => {
                  setRows(
                    next.map((r, i) => ({
                      ...r,
                      section: res.rows[i]?.section || r.section,
                      track: res.rows[i]?.track ? res.rows[i].track!.replace(/^T/i, '') : r.track,
                      electives: res.rows[i]?.electives ?? [],
                      error: res.rows[i]?.error || undefined,
                    })),
                  )
                  setWarnings(res.warnings)
                })
              }}
            >
              {copy.imports.usePasted}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}

function DeriveDialog({
  cohort,
  open,
  onOpenChange,
}: {
  cohort: CohortDetail
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const m = useCohortMutations(cohort.id)
  const [text, setText] = useState('')
  const [result, setResult] = useState<Schemas['DeriveOut'] | null>(null)
  const rows = () =>
    text
      .replace(/\r/g, '')
      .split('\n')
      .map((l) =>
        l
          .split(/\t|,/)
          .map((c) => c.trim())
          .filter(Boolean),
      )
      .filter((c) => c.length >= 2)
      .map((c) => {
        const keys = new Set(cohort.options.map((o) => o.key))
        const last = c[c.length - 1]
        const practical = c.length > 2 && !keys.has(last) ? last : ''
        return {
          section: c[0],
          electives: c.slice(1, practical ? -1 : undefined),
          practical_group: practical,
        }
      })
  const run = (apply: boolean) =>
    m.derive.mutate(
      { rows: rows(), apply },
      {
        onSuccess: (res) => {
          setResult(res)
          if (apply) {
            toast.success(copy.common.saved)
            onOpenChange(false)
          }
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    )
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{copy.classes.deriveTitle}</DialogTitle>
          <DialogDescription>{copy.classes.deriveIntro}</DialogDescription>
        </DialogHeader>
        <Textarea
          rows={8}
          className="font-mono text-xs"
          value={text}
          aria-label={copy.classes.deriveTitle}
          onChange={(e) => setText(e.target.value)}
        />
        {result && (
          <div className="max-h-56 overflow-auto rounded-md bg-surface-2 p-3 text-sm tabular">
            {result.warnings.map((w) => (
              <p key={w} className="text-warning-text">
                {w}
              </p>
            ))}
            {result.combinations.map((c) => (
              <p key={c.code} className={c.error ? 'text-clash-text' : ''}>
                {c.code}: {c.strength} {c.error && `(${c.error})`}
              </p>
            ))}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" disabled={!text.trim()} onClick={() => run(false)}>
            {copy.classes.derivePreview}
          </Button>
          <Button
            disabled={!result || result.combinations.some((c) => c.error)}
            onClick={() => run(true)}
          >
            {copy.classes.deriveApply}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function ClassElectives({ cohort }: { cohort: CohortDetail }) {
  const [derive, setDerive] = useState(false)
  const [offer, setOffer] = useState(false)
  const comboKey = cohort.group_sets.find((g) => g.kind === 'combinations')?.rev ?? 0
  return (
    <div className="flex flex-col gap-8">
      {cohort.lectures_with ? (
        <p className="text-[13px] text-fg-muted">{copy.classes.offerElectives.lecturesWith}</p>
      ) : cohort.term_id && cohort.semester ? (
        <>
          <Button variant="outline" className="self-start" onClick={() => setOffer(true)}>
            {copy.classes.offerElectives.button}
          </Button>
          <ElectiveOffersDialog cohort={cohort} open={offer} onOpenChange={setOffer} />
        </>
      ) : null}
      <section aria-label={copy.classes.bulkTitle} className="flex flex-col gap-2">
        <h3 className="font-medium text-ink">{copy.classes.bulkTitle}</h3>
        <p className="text-[13px] text-fg-muted">{copy.classes.bulkHelp}</p>
        {(
          [
            ['elective_options', copy.classes.bulkOptions],
            ['student_choices', copy.classes.bulkChoices],
            ['combinations', copy.classes.bulkCombos],
          ] as const
        ).map(([entity, label]) => (
          <div key={entity} className="flex flex-wrap items-center gap-2">
            <span className="w-72 text-[13px] text-fg-muted">{label}</span>
            <BulkButtons entity={entity} termId={cohort.term_id} size="sm" />
          </div>
        ))}
      </section>
      <OptionsEditor key={`opts-${optionsSignature(cohort.options)}`} cohort={cohort} />
      {cohort.options.length > 0 && (
        <>
          <CombinationsEditor
            key={`combos-${comboKey}-${cohort.combination_count}`}
            cohort={cohort}
          />
          <Button variant="outline" className="self-start" onClick={() => setDerive(true)}>
            <Users />
            {copy.classes.deriveTitle}
          </Button>
          <DeriveDialog cohort={cohort} open={derive} onOpenChange={setDerive} />
        </>
      )}
    </div>
  )
}
