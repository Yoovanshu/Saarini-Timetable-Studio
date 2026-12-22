/**
 * Subjects for a class (Who teaches what toolbar): pick a class, then tick the subjects it has
 * this term, add a course from the list or make a new one, and set who attends and the lecture,
 * tutorial and practical periods a week. A subject that is already set up shows who attends as
 * text and only its three period numbers can change; it is sent only when one did. "Check" shows
 * what a save would add, change or leave, and warns about placed classes a change would remove
 * (one box to confirm). "Save" does it in one step (sessions, tutorial groups and Group A /
 * Group B practicals included) and can be undone from Recent imports. Subjects are never
 * deleted here. The row rules live in plan-rows (unit tested).
 * Depends on: features/offerings/{plan-api,plan-rows}, features/classes/api, features/master/api,
 * components/common (Combobox, ConfirmDialog), components/ui.
 */
import { AlertTriangle, Loader2, Plus, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Combobox } from '@/components/common/Combobox'
import { Field } from '@/components/common/Field'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useCohorts } from '@/features/classes/api'
import { useCourses, useLookupList } from '@/features/master/api'
import { ApiError } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import {
  checkPlan,
  type Plan,
  type PlanIn,
  type PlanReport,
  useCommitPlan,
  usePlan,
} from './plan-api'
import {
  commonGroups,
  GROUP_CHOICES,
  groupsOf,
  groupsOptions,
  hasPractical,
  initialRows,
  isDirty,
  isNewRow,
  joinNames,
  KINDS,
  localErrors,
  type NewCourse,
  periodErrors,
  PLAN_FIELD,
  type Row,
  rowsToSend,
  setNewRowsGroups,
  shown,
  toRowIn,
} from './plan-rows'

const NO_TYPE = '__none'

function PlanEditor({
  termId,
  plan,
  onDone,
  onDirty,
}: {
  termId: number
  plan: Plan
  onDone: () => void
  onDirty: (dirty: boolean) => void
}) {
  const t = copy.subjects
  const courseList = useCourses()
  const types = useLookupList('course_type')
  const commit = useCommitPlan(termId)
  const [start] = useState<Row[]>(() => initialRows(plan))
  const [rows, setRows] = useState<Row[]>(start)
  const [report, setReport] = useState<{ sig: string; keys: string[]; data: PlanReport } | null>(
    null,
  )
  const [checking, setChecking] = useState(false)
  const [asked, setAsked] = useState(false)
  const [checkError, setCheckError] = useState<{ sig: string; text: string } | null>(null)
  const [confirmed, setConfirmed] = useState<string | null>(null)
  const [counter, setCounter] = useState(0)

  useEffect(() => {
    onDirty(isDirty(rows, start))
  }, [rows, start, onDirty])
  useEffect(() => () => onDirty(false), [onDirty])

  const courses = useMemo(
    () => new Map((courseList.data ?? []).map((c) => [c.id, c])),
    [courseList.data],
  )
  const whoOptions = plan.who_choices
  const sending = rowsToSend(rows)
  const suggested = rows.filter((r) => r.state === 'suggested' || r.state === 'added')
  const allSuggested = suggested.length > 0 && suggested.every((r) => r.ticked)
  const taken = new Set(rows.map((r) => r.courseId).filter((x): x is number => x != null))
  const body: PlanIn = {
    cohort_id: plan.cohort_id,
    rows: sending.map(toRowIn),
    skip_errors: false,
  }
  // What is typed is part of the signature, so a bad number never looks like a blank one.
  const sig = JSON.stringify({
    body,
    typed: sending.map((r) => KINDS.map((k) => shown(r, k, courses.get(r.courseId ?? -1)))),
  })
  const fresh = report && report.sig === sig ? report : null
  const problems = fresh ? fresh.data.rows.filter((r) => r.status === 'error').length : 0
  const removing = fresh ? fresh.data.rows.filter((r) => (r.removes?.placed ?? 0) > 0).length : 0
  const removalOk = removing === 0 || confirmed === sig
  const local = localErrors(rows, courses, asked)
  const badNumbers = sending.some((r) => Object.keys(periodErrors(r, courses)).length > 0)

  const patch = (key: string, p: Partial<Row>) =>
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...p } : r)))
  const setNumber = (row: Row, kind: (typeof KINDS)[number], v: string) => {
    if (row.fresh)
      patch(row.key, { fresh: { ...row.fresh, nums: { ...row.fresh.nums, [kind]: v } } })
    else patch(row.key, { edits: { ...row.edits, [kind]: v } })
  }
  const setGroups = (row: Row, n: number) => patch(row.key, { groups: n })
  const allGroups = commonGroups(rows, courses)
  const anyNew = rows.some((r) => isNewRow(r) && hasPractical(r, courses.get(r.courseId ?? -1)))
  const addCourse = (id: string | null) => {
    const course = courses.get(Number(id))
    if (!course) return
    setCounter((n) => n + 1)
    setRows((rs) => [
      ...rs,
      {
        key: `add${counter}`,
        state: 'added',
        ticked: true,
        courseId: course.id,
        who: 'All',
        edits: {},
      },
    ])
  }
  const addNew = (name = '') => {
    setCounter((n) => n + 1)
    setRows((rs) => [
      ...rs,
      {
        key: `new${counter}`,
        state: 'new',
        ticked: true,
        courseId: null,
        who: 'All',
        edits: {},
        fresh: { name, code: '', type: '', nums: { lecture: '3', tutorial: '', practical: '' } },
      },
    ])
  }

  /** Every message of a row, with the field it belongs to (for aria-invalid and describedby). */
  const reportFor = (r: Row) => {
    const at = fresh?.keys.indexOf(r.key) ?? -1
    const server = at >= 0 ? fresh?.data.rows.find((x) => x.index === at) : undefined
    const mine = local[r.key]
    const errors: { field: string; text: string }[] = []
    if (mine?.name) errors.push({ field: 'name', text: mine.name })
    for (const k of KINDS) {
      const text = mine?.periods[k]
      if (text) errors.push({ field: PLAN_FIELD[k], text })
    }
    for (const [field, text] of Object.entries(server?.errors ?? {}))
      if (!errors.some((e) => e.field === field)) errors.push({ field, text })
    const warnings = [...new Set([...(server?.warnings ?? []), ...(r.plan?.group_problems ?? [])])]
    return { errors, warnings }
  }

  const runCheck = async () => {
    setAsked(true)
    if (Object.keys(localErrors(rows, courses, true)).length) return
    setChecking(true)
    setCheckError(null)
    try {
      const data = await checkPlan(termId, body)
      setReport({ sig, keys: sending.map((r) => r.key), data })
    } catch (e) {
      // A 422 only has a general sentence; say so here, where it can be seen.
      const text = e instanceof ApiError && e.status === 422 ? t.checkFailed : errorMessage(e)
      setCheckError({ sig, text })
    } finally {
      setChecking(false)
    }
  }
  const save = () =>
    commit.mutate(removing > 0 ? { ...body, confirm_removals: true } : body, {
      onSuccess: (r) => {
        toast.success(t.saved(r.summary.new ?? 0, r.summary.update ?? 0), {
          description: t.undoLine,
        })
        onDone()
      },
      onError: (e) => toast.error(errorMessage(e)),
    })

  const summary = fresh?.data.summary
  const courseOptions = (courseList.data ?? [])
    .filter((c) => !taken.has(c.id))
    .map((c) => ({ value: String(c.id), label: c.name, hint: c.code ?? undefined }))
  const whoLabel = (value: string) => whoOptions.find((w) => w.value === value)?.label ?? value

  return (
    <>
      <div className="min-h-0 overflow-y-auto pr-1">
        <div className="flex flex-col gap-4">
          {plan.classes.length > 1 && (
            <p className="text-[13px] text-fg-muted">
              {t.sharedLine(joinNames(plan.classes.map((c) => c.name)))}
            </p>
          )}
          {anyNew && (
            <div className="flex flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium text-ink">{t.groupsAll}</span>
                <Select
                  value={allGroups == null ? undefined : String(allGroups)}
                  onValueChange={(v) => setRows((rs) => setNewRowsGroups(rs, Number(v)))}
                >
                  <SelectTrigger size="sm" className="w-52" aria-label={t.groupsAllLabel}>
                    <SelectValue placeholder={t.groupsAllPick} />
                  </SelectTrigger>
                  <SelectContent>
                    {GROUP_CHOICES.map((g) => (
                      <SelectItem key={g} value={String(g)}>
                        {t.groupsLabel(g)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <p className="text-[13px] text-fg-subtle">{t.groupsRule}</p>
            </div>
          )}
          <div className="overflow-x-auto rounded-lg bg-surface-2">
            <table className="w-full min-w-[820px] text-left text-sm" aria-label={t.table}>
              <thead>
                <tr className="border-b border-border-strong text-fg-muted">
                  <th className="w-12 px-3 py-2.5 font-medium">
                    <Checkbox
                      aria-label={t.tickAll}
                      disabled={suggested.length === 0}
                      checked={allSuggested}
                      onCheckedChange={(c) =>
                        setRows((rs) =>
                          rs.map((r) =>
                            r.state === 'suggested' || r.state === 'added'
                              ? { ...r, ticked: c === true }
                              : r,
                          ),
                        )
                      }
                    />
                  </th>
                  <th className="px-3 py-2.5 font-medium">{t.course}</th>
                  <th className="w-52 px-3 py-2.5 font-medium">{t.who}</th>
                  {KINDS.map((k) => (
                    <th key={k} className="w-24 px-2 py-2.5 text-right font-medium">
                      {t.heads[k]}
                    </th>
                  ))}
                  <th className="w-56 px-3 py-2.5 font-medium">{t.groupsHead}</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={7} className="px-3 py-4 text-fg-muted">
                      {t.none}
                    </td>
                  </tr>
                )}
                {rows.map((r) => {
                  const course = courses.get(r.courseId ?? -1)
                  const name = r.fresh
                    ? r.fresh.name || t.newNameBlank
                    : (r.plan?.name ?? course?.name ?? '')
                  const code = r.fresh ? '' : (r.plan?.code ?? course?.code ?? '')
                  const manual = r.state === 'manual'
                  const { errors, warnings } = reportFor(r)
                  const errOf = (field: string) => errors.find((e) => e.field === field)
                  const errId = (field: string) => `err-${r.key}-${field}`
                  const whoValues = whoOptions.some((w) => w.value === r.who)
                    ? whoOptions
                    : [...whoOptions, { value: r.who, label: r.who, kind: 'section' }]
                  return (
                    <tr key={r.key} className="border-b border-border align-top last:border-0">
                      <td className="px-3 py-3">
                        <Checkbox
                          aria-label={t.tickRow(name)}
                          checked={r.ticked}
                          disabled={r.state === 'existing' || manual}
                          onCheckedChange={(c) => patch(r.key, { ticked: c === true })}
                        />
                      </td>
                      <td className="px-3 py-2.5">
                        {r.fresh ? (
                          <div className="flex flex-col gap-2">
                            <Input
                              aria-label={t.newName}
                              placeholder={t.newName}
                              value={r.fresh.name}
                              maxLength={200}
                              aria-invalid={errOf('name') ? true : undefined}
                              aria-describedby={errOf('name') ? errId('name') : undefined}
                              onChange={(e) =>
                                patch(r.key, {
                                  fresh: { ...(r.fresh as NewCourse), name: e.target.value },
                                })
                              }
                            />
                            <div className="flex flex-wrap gap-2">
                              <Input
                                aria-label={t.newCode}
                                placeholder={t.newCode}
                                className="w-28"
                                value={r.fresh.code}
                                maxLength={32}
                                onChange={(e) =>
                                  patch(r.key, {
                                    fresh: { ...(r.fresh as NewCourse), code: e.target.value },
                                  })
                                }
                              />
                              <Select
                                value={r.fresh.type || NO_TYPE}
                                onValueChange={(v) =>
                                  patch(r.key, {
                                    fresh: {
                                      ...(r.fresh as NewCourse),
                                      type: v === NO_TYPE ? '' : v,
                                    },
                                  })
                                }
                              >
                                <SelectTrigger size="sm" className="w-40" aria-label={t.newType}>
                                  <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                  <SelectItem value={NO_TYPE}>{t.typeNone}</SelectItem>
                                  {(types.data ?? []).map((x) => (
                                    <SelectItem key={x.key} value={x.key ?? ''}>
                                      {x.label}
                                    </SelectItem>
                                  ))}
                                </SelectContent>
                              </Select>
                              <Button
                                type="button"
                                variant="subtle"
                                size="icon-sm"
                                aria-label={t.removeNew(name)}
                                onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}
                              >
                                <X />
                              </Button>
                            </div>
                          </div>
                        ) : (
                          <div className="flex flex-col gap-0.5">
                            {code && (
                              <span className="text-xs whitespace-nowrap text-fg-muted tabular">
                                {code}
                              </span>
                            )}
                            <span className="flex flex-wrap items-center gap-2 font-medium text-ink">
                              {name}
                              {r.state === 'suggested' && (
                                <Badge variant="neutral">{t.suggested}</Badge>
                              )}
                              {r.state === 'added' && (
                                <Button
                                  type="button"
                                  variant="subtle"
                                  size="icon-sm"
                                  aria-label={t.removeNew(name)}
                                  onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}
                                >
                                  <X />
                                </Button>
                              )}
                            </span>
                            {manual && (
                              <span className="text-[13px] text-fg-muted">
                                {r.plan?.manual_reason || t.handMade}
                              </span>
                            )}
                          </div>
                        )}
                        {errors.map((e) => (
                          <p
                            key={e.field}
                            id={errId(e.field)}
                            role="alert"
                            className="mt-1 text-[13px] text-clash-text"
                          >
                            {e.text}
                          </p>
                        ))}
                        {warnings.map((m) => (
                          <p
                            key={m}
                            className="mt-1 flex items-start gap-1.5 text-[13px] text-warning-text"
                          >
                            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                            {m}
                          </p>
                        ))}
                      </td>
                      <td className="px-3 py-2.5">
                        {manual ? null : r.state === 'existing' ? (
                          <span className="text-fg">{whoLabel(r.who)}</span>
                        ) : (
                          <Select value={r.who} onValueChange={(v) => patch(r.key, { who: v })}>
                            <SelectTrigger
                              size="sm"
                              className="w-full"
                              aria-label={t.whoFor(name)}
                              aria-invalid={errOf('who') ? true : undefined}
                              aria-describedby={errOf('who') ? errId('who') : undefined}
                            >
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {whoValues.map((w) => (
                                <SelectItem key={w.value} value={w.value}>
                                  {w.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        )}
                      </td>
                      {KINDS.map((k) => (
                        <td key={k} className="px-2 py-2.5 text-right">
                          {manual ? (
                            <span className="tabular">{shown(r, k, course)}</span>
                          ) : (
                            <Input
                              inputMode="numeric"
                              className="ml-auto h-8 w-16 text-right"
                              aria-label={t.periodsFor(t[k], name)}
                              aria-invalid={errOf(PLAN_FIELD[k]) ? true : undefined}
                              aria-describedby={
                                errOf(PLAN_FIELD[k]) ? errId(PLAN_FIELD[k]) : undefined
                              }
                              value={shown(r, k, course)}
                              onChange={(e) => setNumber(r, k, e.target.value)}
                            />
                          )}
                        </td>
                      ))}
                      <td className="px-3 py-2.5">
                        {manual || !hasPractical(r, course) ? null : r.state === 'existing' ? (
                          <span className="text-fg">{t.groupsLabel(groupsOf(r))}</span>
                        ) : (
                          <Select
                            value={String(groupsOf(r))}
                            onValueChange={(v) => setGroups(r, Number(v))}
                          >
                            <SelectTrigger
                              size="sm"
                              className="w-full"
                              aria-label={t.groupsFor(name)}
                            >
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {groupsOptions(groupsOf(r)).map((o) => (
                                <SelectItem key={o.value} value={o.value}>
                                  {o.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <div className="flex flex-col gap-1 text-[13px] text-fg-subtle">
            <p>{t.periodsHelp}</p>
            <p>{t.practicalHelp}</p>
            <p>{t.groupsHelp}</p>
            <p>{t.removeHelp}</p>
          </div>
          <section className="flex flex-wrap items-end gap-3 rounded-lg bg-surface-2 p-4">
            <h3 className="w-full font-medium text-ink">{t.addTitle}</h3>
            <div className="flex w-72 flex-col gap-1.5">
              <Combobox
                options={courseOptions}
                value={null}
                onChange={addCourse}
                onCreate={(text) => addNew(text)}
                placeholder={t.pick}
                ariaLabel={t.pickLabel}
              />
            </div>
            <Button type="button" variant="outline" onClick={() => addNew()}>
              <Plus />
              {t.newCourse}
            </Button>
          </section>
          <div className="flex flex-wrap items-center gap-2" aria-live="polite">
            {summary && (
              <>
                {summary.new > 0 && (
                  <Badge variant="success">
                    {summary.new} {t.summaryAdd}
                  </Badge>
                )}
                {summary.update > 0 && (
                  <Badge variant="default">
                    {summary.update} {t.summaryChange}
                  </Badge>
                )}
                {summary.unchanged > 0 && (
                  <Badge variant="neutral">
                    {summary.unchanged} {t.summaryKeep}
                  </Badge>
                )}
                {summary.courses_new > 0 && (
                  <Badge variant="neutral">{t.summaryCourses(summary.courses_new)}</Badge>
                )}
                {problems > 0 ? (
                  <span className="text-clash-text">{t.fixFirst}</span>
                ) : (
                  <span className="text-fg-muted">{t.checkedOk}</span>
                )}
              </>
            )}
            {checking && <Loader2 className="size-4 animate-spin text-fg-subtle" aria-hidden />}
          </div>
          {checkError?.sig === sig && (
            <p role="alert" className="text-clash-text">
              {checkError.text}
            </p>
          )}
          {sending.length === 0 ? (
            <p className="text-[13px] text-fg-muted">{t.nothingTicked}</p>
          ) : (
            badNumbers && <p className="text-[13px] text-fg-muted">{t.fixNumbers}</p>
          )}
          {removing > 0 && (
            <div className="flex items-center gap-2">
              <Checkbox
                id="confirm-removals"
                checked={confirmed === sig}
                onCheckedChange={(c) => setConfirmed(c === true ? sig : null)}
              />
              <Label htmlFor="confirm-removals" className="font-normal">
                {t.confirmRemoval}
              </Label>
            </div>
          )}
        </div>
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={onDone}>
          {copy.common.close}
        </Button>
        <Button
          variant="outline"
          disabled={checking || commit.isPending || sending.length === 0 || badNumbers}
          onClick={() => void runCheck()}
        >
          {checking ? t.checking : t.check}
        </Button>
        <Button disabled={!fresh || problems > 0 || !removalOk || commit.isPending} onClick={save}>
          {commit.isPending ? t.saving : t.save}
        </Button>
      </DialogFooter>
    </>
  )
}

export function SubjectsDialog({
  termId,
  initialClassId,
  open,
  onOpenChange,
}: {
  termId: number
  initialClassId: number | null
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const t = copy.subjects
  const cohorts = useCohorts(termId)
  const [chosen, setChosen] = useState<number | null>(null)
  const [dirty, setDirty] = useState(false)
  const [pending, setPending] = useState<number | null>(null)
  const classId = chosen ?? initialClassId ?? cohorts.data?.[0]?.id ?? null
  const plan = usePlan(termId, classId, open)
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) {
          setChosen(null)
          setDirty(false)
          setPending(null)
        }
        onOpenChange(o)
      }}
    >
      <DialogContent className="max-h-[92vh] grid-rows-[auto_auto_1fr_auto] sm:max-w-5xl">
        <DialogHeader>
          <DialogTitle>{t.title}</DialogTitle>
          <DialogDescription>{t.intro}</DialogDescription>
        </DialogHeader>
        <Field label={t.classLabel}>
          <Select
            value={classId ? String(classId) : undefined}
            onValueChange={(v) => {
              if (Number(v) === classId) return
              if (dirty) setPending(Number(v))
              else setChosen(Number(v))
            }}
          >
            <SelectTrigger className="w-72">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(cohorts.data ?? []).map((c) => (
                <SelectItem key={c.id} value={String(c.id)}>
                  {c.display_name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        {plan.isLoading || plan.isFetching ? (
          <p className="text-fg-muted">{copy.common.loading}</p>
        ) : plan.error || !plan.data ? (
          <p role="alert" className="text-clash-text">
            {plan.error ? errorMessage(plan.error) : t.loadError}
          </p>
        ) : (
          <PlanEditor
            key={`${plan.data.cohort_id}-${plan.dataUpdatedAt}`}
            termId={termId}
            plan={plan.data}
            onDone={() => onOpenChange(false)}
            onDirty={setDirty}
          />
        )}
        <ConfirmDialog
          open={pending !== null}
          onOpenChange={(o) => {
            if (!o) setPending(null)
          }}
          title={t.discardTitle}
          body={t.discardBody}
          actionLabel={t.discardAction}
          destructive
          onConfirm={() => {
            setChosen(pending)
            setDirty(false)
            setPending(null)
          }}
        />
      </DialogContent>
    </Dialog>
  )
}
