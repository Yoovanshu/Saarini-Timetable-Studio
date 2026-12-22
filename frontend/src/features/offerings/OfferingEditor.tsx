/**
 * Add or edit a course for a class (spec 11.4 "Who teaches what"): course (create inline),
 * who attends, a structure preset, and per part its batches (teachers, periods a week, how the
 * periods are split, teaching mode, students, fixed times). A live preview shows the sessions
 * this creates, the class's weekly load and a mini week.
 * A tutorial or practical can have its groups made automatically: the editor then shows its
 * settings (largest group or groups per lecture group, teachers per class) and a read-only
 * summary of the groups, each with an "Auto" badge. Editing a group's students makes it a hand-
 * made group; changing its teacher does not.
 * Depends on: features/offerings/{api,presets,groups-api,TeacherPicker}, components/common.
 */
import { useQuery } from '@tanstack/react-query'
import { ChevronDown, Plus, Trash2, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

import { AudienceBuilder } from '@/components/common/AudienceBuilder'
import { ChipToggleGroup } from '@/components/common/ChipToggleGroup'
import { Combobox } from '@/components/common/Combobox'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Field } from '@/components/common/Field'
import { type MiniCell, MiniWeek } from '@/components/common/MiniWeek'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { type Audience, useClassLoad, useCohort, useCohorts } from '@/features/classes/api'
import { LoadBar } from '@/features/classes/ClassTime'
import { BLOCK_PATTERNS } from '@/features/courses/CourseForm'
import { useAvailability, useCourses, useLookupList, useSaveCourse } from '@/features/master/api'
import { useSolverSettings } from '@/features/rules/api'
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

import {
  type BatchIn,
  type ComponentIn,
  type Offering,
  type OfferingIn,
  previewOffering,
  useDeleteOffering,
  useSaveOffering,
} from './api'
import { useSplitLecture } from './groups-api'
import {
  applyPreset,
  autoDefaults,
  type AutoGroup,
  blankBatch,
  blankComponent,
  type Preset,
} from './presets'
import { DEFAULT_GROUPS, groupsOptions } from './plan-rows'
import { TeacherPicker } from './TeacherPicker'

const KIND_SHORT: Record<string, string> = {
  lecture: 'L',
  tutorial: 'T',
  practical: 'P',
  other: 'O',
}

function toDraft(o: Offering | null, cohortId: number): OfferingIn {
  if (!o)
    return {
      course_id: 0,
      audience: { any: [{ cohort: cohortId }] },
      components: [],
      label_override: '',
      colour_override: null,
      needs_review: false,
      notes: '',
    }
  return {
    course_id: o.course_id,
    audience: o.audience,
    label_override: o.label_override,
    colour_override: o.colour_override,
    needs_review: false,
    notes: o.notes,
    components: o.components.map((c) => ({
      id: c.id,
      kind: c.kind as ComponentIn['kind'],
      label: c.label,
      chain_batches: c.chain_batches,
      needs_hall: c.needs_hall,
      required_features: c.required_features,
      preferred_halls: c.preferred_halls,
      auto_group: (c.auto_group ?? null) as ComponentIn['auto_group'],
      batches: c.batches.map((b) => ({
        id: b.id,
        name: b.name,
        audience: b.audience,
        headcount_override: b.headcount_override,
        periods_per_week: b.periods_per_week,
        block_pattern: b.block_pattern,
        teacher_ids: b.teacher_ids,
        teaching_mode: b.teaching_mode as BatchIn['teaching_mode'],
        preferred_halls: b.preferred_halls,
        hall_lock: b.hall_lock,
        required_features: b.required_features,
        pins: b.pins as BatchIn['pins'],
        is_auto: b.is_auto,
        chain_group: b.chain_group,
      })),
    })),
  }
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

function PinsEditor({
  pins,
  onChange,
  termId,
}: {
  pins: BatchIn['pins']
  onChange: (p: BatchIn['pins']) => void
  termId: number
}) {
  const { data } = useTimeTemplate(termId)
  const periods = data?.periods ?? []
  const list = pins ?? []
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[13px] font-medium">{copy.offerings.pins}</span>
      <span className="text-xs text-fg-subtle">{copy.offerings.pinHelp}</span>
      {list.map((p, i) => (
        <div key={i} className="flex items-center gap-2">
          <Select
            value={String(p.day)}
            onValueChange={(v) =>
              onChange(list.map((x, j) => (j === i ? { ...x, day: Number(v) } : x)))
            }
          >
            <SelectTrigger
              size="sm"
              className="w-32"
              aria-label={`${copy.offerings.pins} ${i + 1}: day`}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {copy.terms.days.slice(0, 6).map((d, di) => (
                <SelectItem key={d} value={String(di)}>
                  {d}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select
            value={String(p.start_period)}
            onValueChange={(v) =>
              onChange(list.map((x, j) => (j === i ? { ...x, start_period: Number(v) } : x)))
            }
          >
            <SelectTrigger
              size="sm"
              className="w-32"
              aria-label={`${copy.offerings.pins} ${i + 1}: period`}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {periods.map((pp) => (
                <SelectItem key={String(pp.index)} value={String(pp.index)}>
                  {String(pp.label)} ({String(pp.start)})
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            type="button"
            variant="subtle"
            size="icon-xs"
            aria-label={copy.common.remove}
            onClick={() => onChange(list.filter((_, j) => j !== i))}
          >
            <X />
          </Button>
        </div>
      ))}
      <Button
        type="button"
        variant="ghost"
        size="xs"
        className="self-start"
        onClick={() => onChange([...list, { day: 0, start_period: 1, hall_id: null }])}
      >
        <Plus />
        {copy.offerings.addPin}
      </Button>
    </div>
  )
}

function AutoPanel({
  kind,
  cfg,
  onChange,
  classes,
  termId,
  coursePeriods,
}: {
  kind: 'tutorial' | 'practical'
  cfg: AutoGroup
  onChange: (c: AutoGroup) => void
  classes: { id: number; name: string }[]
  termId: number
  /** The course's own tutorial periods a week, when known (shown as a hint under the field). */
  coursePeriods?: number | null
}) {
  const settings = useSolverSettings(termId)
  const set = (patch: Partial<AutoGroup>) => onChange({ ...cfg, ...patch })
  const pool = cfg.teacher_pool ?? {}
  const keys = classes.length > 1 ? classes : [{ id: 0, name: copy.offerings.auto.allClasses }]
  const poolKey = (id: number) => (id === 0 ? 'all' : String(id))
  const num = (v: string) => (v.trim() ? Number(v.replace(/\D/g, '')) || null : null)
  return (
    <div className="flex flex-col gap-3 rounded-md border border-border bg-surface p-3">
      <p className="text-[13px] text-fg-muted">{copy.offerings.auto.help}</p>
      <div className="flex flex-wrap items-start gap-4">
        {kind === 'tutorial' ? (
          <Field label={copy.offerings.auto.maxSize}>
            <Input
              inputMode="numeric"
              className="w-40 tabular"
              value={cfg.max_size ? String(cfg.max_size) : ''}
              placeholder={copy.offerings.auto.maxSizePlaceholder(
                settings.data?.tutorial_max ?? 30,
              )}
              onChange={(e) => set({ max_size: num(e.target.value) })}
            />
          </Field>
        ) : (
          <Field label={copy.offerings.auto.parts} help={copy.offerings.auto.partsHelp}>
            {cfg.parts == null || cfg.parts === 1 || cfg.parts === 2 ? (
              <Select
                value={String(cfg.parts ?? DEFAULT_GROUPS)}
                onValueChange={(v) => set({ parts: Number(v) })}
              >
                <SelectTrigger className="w-60">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {groupsOptions(cfg.parts ?? DEFAULT_GROUPS).map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                      {o.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <Input
                inputMode="numeric"
                className="w-24 tabular"
                value={cfg.parts ? String(cfg.parts) : ''}
                onChange={(e) => set({ parts: num(e.target.value) })}
              />
            )}
          </Field>
        )}
        <div className="flex flex-col gap-1.5">
          <Field label={copy.offerings.auto.periods}>
            <Input
              inputMode="numeric"
              className="w-24 tabular"
              value={String(cfg.periods ?? 1)}
              onChange={(e) => set({ periods: num(e.target.value) ?? 1 })}
            />
          </Field>
          {kind === 'tutorial' && coursePeriods ? (
            <p
              className={cn(
                'text-xs',
                (cfg.periods ?? 1) > coursePeriods ? 'text-warning-text' : 'text-fg-subtle',
              )}
            >
              {copy.offerings.auto.courseTutorialPeriods(coursePeriods)}
              {(cfg.periods ?? 1) > coursePeriods && ` ${copy.offerings.auto.moreThanCourse}`}
            </p>
          ) : null}
        </div>
      </div>
      {kind === 'practical' && (
        <div className="flex items-center gap-2">
          <Switch
            id="auto-lecture-teacher"
            checked={cfg.teacher_source === 'lecture'}
            onCheckedChange={(on) => set({ teacher_source: on ? 'lecture' : 'pool' })}
          />
          <Label htmlFor="auto-lecture-teacher" className="font-normal">
            {copy.offerings.auto.sameAsLecture}
          </Label>
        </div>
      )}
      {cfg.teacher_source === 'pool' && (
        <div className="flex flex-col gap-2">
          <p className="text-xs text-fg-subtle">{copy.offerings.auto.teachersHelp}</p>
          {keys.map((k) => (
            <TeacherPicker
              key={k.id}
              label={copy.offerings.auto.teachersFor(k.name)}
              value={pool[poolKey(k.id)] ?? []}
              onChange={(ids) => set({ teacher_pool: { ...pool, [poolKey(k.id)]: ids } })}
            />
          ))}
        </div>
      )}
    </div>
  )
}

function BatchEditor({
  batch,
  onChange,
  onRemove,
  termId,
  courseAudience,
}: {
  batch: BatchIn
  onChange: (b: BatchIn) => void
  onRemove?: () => void
  termId: number
  courseAudience: Audience | null
}) {
  const [more, setMore] = useState(false)
  const set = (patch: Partial<BatchIn>) => onChange({ ...batch, ...patch })
  // changing a group's students makes it a hand-made group; a new teacher does not
  const setStudents = (audience: BatchIn['audience']) =>
    onChange({ ...batch, audience, is_auto: false })
  return (
    <div className="flex flex-col gap-3 rounded-md border border-border p-3">
      {batch.is_auto && (
        <Badge variant="neutral" className="self-start">
          {copy.offerings.auto.badge}
        </Badge>
      )}
      <div className="grid items-end gap-3 sm:grid-cols-[1fr_110px_120px_auto]">
        <Field label={copy.offerings.batchName}>
          <Input
            value={batch.name}
            maxLength={60}
            onChange={(e) => set({ name: e.target.value })}
          />
        </Field>
        <Field label={copy.offerings.periodsPerWeek}>
          <Input
            inputMode="numeric"
            className="tabular"
            value={String(batch.periods_per_week)}
            onChange={(e) =>
              set({ periods_per_week: Number(e.target.value.replace(/\D/g, '')) || 0 })
            }
          />
        </Field>
        <Field label={copy.offerings.blockPattern}>
          <Select
            value={batch.block_pattern ?? 'auto'}
            onValueChange={(v) => set({ block_pattern: v })}
          >
            <SelectTrigger className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {BLOCK_PATTERNS.map((b) => (
                <SelectItem key={b} value={b}>
                  {b === 'auto' ? copy.courses.automatic : b}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        {onRemove && (
          <Button
            type="button"
            variant="subtle"
            size="icon"
            aria-label={`${copy.common.remove} ${batch.name}`}
            onClick={onRemove}
          >
            <Trash2 />
          </Button>
        )}
      </div>
      <TeacherPicker
        label={`${copy.offerings.teachers}: ${batch.name}`}
        value={batch.teacher_ids ?? []}
        onChange={(ids) => set({ teacher_ids: ids })}
      />
      {(batch.teacher_ids ?? []).length > 1 && (
        <div className="flex items-center gap-2">
          <Label className="font-normal text-fg-muted">{copy.offerings.teachingMode}</Label>
          <Select
            value={batch.teaching_mode ?? 'co_teach'}
            onValueChange={(v) => set({ teaching_mode: v as BatchIn['teaching_mode'] })}
          >
            <SelectTrigger size="sm" className="w-48">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(copy.offerings.modes).map(([k, l]) => (
                <SelectItem key={k} value={k}>
                  {l}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
      <button
        type="button"
        className="flex items-center gap-1 self-start text-[13px] text-primary-text hover:underline"
        aria-expanded={more}
        onClick={() => setMore(!more)}
      >
        <ChevronDown
          className={cn('size-3.5 transition-transform', more && 'rotate-180')}
          aria-hidden
        />
        {copy.offerings.advanced}
      </button>
      {more && (
        <div className="flex flex-col gap-4 border-t border-border pt-3">
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <Switch
                id={`same-${batch.name}`}
                checked={!batch.audience}
                onCheckedChange={(on) =>
                  setStudents(on ? null : (courseAudience as BatchIn['audience']))
                }
              />
              <Label htmlFor={`same-${batch.name}`} className="font-normal">
                {copy.offerings.batchAudience}: {copy.offerings.sameAsCourse.toLowerCase()}
              </Label>
            </div>
            {batch.audience && (
              <AudienceBuilder
                termId={termId}
                value={batch.audience as Audience}
                onChange={(a) => setStudents(a as BatchIn['audience'])}
                restrictTo={courseAudience}
              />
            )}
          </div>
          <PinsEditor termId={termId} pins={batch.pins} onChange={(p) => set({ pins: p })} />
        </div>
      )}
    </div>
  )
}

export function OfferingEditor({
  termId,
  cohortId,
  offering,
  onSaved,
  onDeleted,
}: {
  termId: number
  cohortId: number
  offering: Offering | null
  onSaved: (o: Offering) => void
  onDeleted?: () => void
}) {
  const courses = useCourses()
  const features = useLookupList('hall_feature')
  const saveCourse = useSaveCourse()
  const cohort = useCohort(cohortId)
  const load = useClassLoad(termId)
  const classGrid = useAvailability('cohort', cohortId)
  const deptGrid = useAvailability('department', 0)
  const save = useSaveOffering(termId)
  const del = useDeleteOffering()
  const allClasses = useCohorts(termId)
  const splitLecture = useSplitLecture()
  const [editing, setEditing] = useState<Set<number>>(new Set())
  const [base, setBase] = useState<OfferingIn>(() => toDraft(offering, cohortId))
  const [preset, setPreset] = useState<Preset>(offering ? 'custom' : 'follow_course')
  const [confirm, setConfirm] = useState(false)
  const course = (courses.data ?? []).find((c) => c.id === base.course_id)
  // Until the user edits a part by hand, the parts follow the chosen preset and course defaults.
  const draft = useMemo<OfferingIn>(
    () =>
      preset === 'custom'
        ? base
        : { ...base, components: applyPreset(preset, cohort.data, course) },
    [base, preset, cohort.data, course],
  )
  const setDraft = (d: OfferingIn) => {
    if (d.components !== draft.components) setPreset('custom')
    setBase(d)
  }

  const debounced = useDebounced(draft, 400)
  const preview = useQuery({
    queryKey: ['offering-preview', termId, JSON.stringify(debounced)],
    queryFn: () => previewOffering(termId, debounced),
    enabled:
      debounced.course_id > 0 && ((debounced.audience as Audience | null)?.any ?? []).length > 0,
    placeholderData: (p) => p,
  })

  const totalPeriods = (draft.components ?? []).reduce(
    (a, c) => a + (c.batches ?? []).reduce((b, x) => b + x.periods_per_week, 0),
    0,
  )
  const classLoad = load.data?.find((l) => l.cohort_id === cohortId)
  const oldPeriods = offering ? offering.total_periods : 0
  const weekCells = useMemo(() => {
    const cells: Record<string, MiniCell> = {}
    for (const g of [deptGrid.data?.grid, classGrid.data?.grid])
      for (const [d, row] of Object.entries(g ?? {}))
        for (const [p, s] of Object.entries(row))
          if (s === 'unavailable') cells[`${d}-${p}`] = { kind: 'unavailable' }
    for (const c of draft.components ?? [])
      for (const b of c.batches ?? [])
        for (const pin of b.pins ?? [])
          cells[`${pin.day}-${pin.start_period}`] = { kind: 'pin', label: b.name }
    return cells
  }, [draft, classGrid.data, deptGrid.data])

  const setComponent = (i: number, c: ComponentIn) => {
    setPreset('custom')
    setDraft({ ...draft, components: (draft.components ?? []).map((x, j) => (j === i ? c : x)) })
  }

  const offeringClasses = ((draft.audience as Audience | null)?.any ?? [])
    .map((t) => t.cohort)
    .filter((id, i, a) => a.indexOf(id) === i)
    .map((id) => ({
      id,
      name: (allClasses.data ?? []).find((x) => x.id === id)?.display_name ?? `#${id}`,
    }))
  const savedBatch = (id: number | null | undefined) =>
    id == null
      ? undefined
      : (offering?.components ?? []).flatMap((c) => c.batches).find((b) => b.id === id)

  const submit = () =>
    save.mutate(
      { id: offering?.id, rev: offering?.rev, body: draft },
      {
        onSuccess: (o) => {
          toast.success(copy.offerings.saved)
          onSaved(o)
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    )

  const sessions = preview.data?.sessions ?? []
  const summary = sessions
    .map(
      (s) =>
        `${KIND_SHORT[s.kind as string] ?? ''}${s.batch === 'Whole class' ? '' : `-${String(s.batch)}`}(${String(s.duration)})`,
    )
    .join(', ')

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_260px]">
      <fieldset className="flex min-w-0 flex-col gap-6">
        <Field label={copy.offerings.course}>
          <Combobox
            options={(courses.data ?? [])
              .filter((c) => c.is_active)
              .map((c) => ({
                value: String(c.id),
                label: c.code ? `${c.code} ${c.name}` : c.name,
              }))}
            value={draft.course_id ? String(draft.course_id) : null}
            onChange={(v) => setDraft({ ...draft, course_id: Number(v) || 0 })}
            onCreate={(name) =>
              saveCourse.mutate(
                { body: { name } },
                {
                  onSuccess: (c) => setDraft({ ...draft, course_id: (c as { id: number }).id }),
                  onError: (e) => toast.error(errorMessage(e)),
                },
              )
            }
          />
        </Field>
        <section className="flex flex-col gap-2">
          <span className="text-sm font-medium">{copy.audience.title}</span>
          <AudienceBuilder
            termId={termId}
            value={draft.audience as Audience}
            onChange={(a) =>
              setDraft({ ...draft, audience: (a ?? { any: [] }) as OfferingIn['audience'] })
            }
          />
        </section>
        {!offering && (
          <Field label={copy.offerings.preset}>
            <Select
              value={preset}
              onValueChange={(v) => {
                if (v === 'custom') setBase({ ...base, components: draft.components })
                setPreset(v as Preset)
              }}
            >
              <SelectTrigger className="w-72">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(copy.offerings.presets).map(([k, l]) => (
                  <SelectItem key={k} value={k}>
                    {l}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
        )}
        {(draft.components ?? []).map((c, i) => (
          <section
            key={i}
            className="flex flex-col gap-3 rounded-lg bg-surface-2 p-4"
            aria-label={copy.offerings.componentKinds[c.kind]}
          >
            <div className="flex items-center gap-2">
              <Select
                value={c.kind}
                onValueChange={(v) => setComponent(i, { ...c, kind: v as ComponentIn['kind'] })}
              >
                <SelectTrigger className="w-40 bg-surface" aria-label={copy.offerings.components}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(copy.offerings.componentKinds).map(([k, l]) => (
                    <SelectItem key={k} value={k}>
                      {l}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {(c.kind === 'tutorial' || c.kind === 'practical') && (
                <div className="flex items-center gap-2">
                  <Switch
                    id={`auto-${i}`}
                    checked={!!c.auto_group}
                    onCheckedChange={(on) =>
                      setComponent(
                        i,
                        on
                          ? {
                              ...c,
                              chain_batches: c.kind === 'practical',
                              auto_group: autoDefaults(
                                c.kind as 'tutorial' | 'practical',
                                c.batches?.[0]?.periods_per_week || 1,
                              ),
                            }
                          : {
                              ...c,
                              auto_group: null,
                              batches: (c.batches ?? []).map((b) => ({ ...b, is_auto: false })),
                            },
                      )
                    }
                  />
                  <Label htmlFor={`auto-${i}`} className="font-normal">
                    {copy.offerings.auto.switch}
                  </Label>
                </div>
              )}
              <div className="flex-1" />
              <Button
                type="button"
                variant="subtle"
                size="icon-sm"
                aria-label={`${copy.common.remove} ${copy.offerings.componentKinds[c.kind]}`}
                onClick={() =>
                  setDraft({
                    ...draft,
                    components: (draft.components ?? []).filter((_, j) => j !== i),
                  })
                }
              >
                <Trash2 />
              </Button>
            </div>
            {c.auto_group && (c.kind === 'tutorial' || c.kind === 'practical') && (
              <>
                <AutoPanel
                  kind={c.kind}
                  cfg={c.auto_group}
                  classes={offeringClasses}
                  termId={termId}
                  coursePeriods={course?.default_tutorial_periods}
                  onChange={(cfg) => setComponent(i, { ...c, auto_group: cfg })}
                />
                <ul className="flex flex-col gap-1" aria-label={copy.offerings.auto.groups(0)}>
                  {(c.batches ?? []).filter((b) => b.is_auto).length === 0 && (
                    <li className="text-[13px] text-fg-subtle">{copy.offerings.auto.none}</li>
                  )}
                  {(c.batches ?? []).map((b, bi) =>
                    b.is_auto ? (
                      <li key={bi} className="flex flex-col gap-2">
                        <div className="flex flex-wrap items-center gap-2 rounded-md bg-surface px-3 py-2">
                          <Badge variant="neutral">{copy.offerings.auto.badge}</Badge>
                          <span className="font-medium">{b.name}</span>
                          <span className="text-[13px] text-fg-muted tabular">
                            {copy.offerings.auto.students(savedBatch(b.id)?.headcount ?? 0)}
                          </span>
                          <span className="flex-1" />
                          <Button
                            type="button"
                            variant="ghost"
                            size="xs"
                            aria-expanded={editing.has(bi + i * 1000)}
                            onClick={() =>
                              setEditing((s) => {
                                const next = new Set(s)
                                const key = bi + i * 1000
                                if (next.has(key)) next.delete(key)
                                else next.add(key)
                                return next
                              })
                            }
                          >
                            {copy.offerings.auto.edit}
                          </Button>
                        </div>
                        {editing.has(bi + i * 1000) && (
                          <BatchEditor
                            batch={b}
                            termId={termId}
                            courseAudience={draft.audience as Audience}
                            onChange={(nb) =>
                              setComponent(i, {
                                ...c,
                                batches: (c.batches ?? []).map((x, j) => (j === bi ? nb : x)),
                              })
                            }
                          />
                        )}
                      </li>
                    ) : null,
                  )}
                </ul>
              </>
            )}
            {(c.batches ?? []).map((b, bi) =>
              c.auto_group && b.is_auto ? null : (
                <BatchEditor
                  key={bi}
                  batch={b}
                  termId={termId}
                  courseAudience={draft.audience as Audience}
                  onChange={(nb) =>
                    setComponent(i, {
                      ...c,
                      batches: (c.batches ?? []).map((x, j) => (j === bi ? nb : x)),
                    })
                  }
                  onRemove={
                    (c.batches ?? []).length > 1
                      ? () =>
                          setComponent(i, {
                            ...c,
                            batches: (c.batches ?? []).filter((_, j) => j !== bi),
                          })
                      : undefined
                  }
                />
              ),
            )}
            <div className="flex flex-wrap items-center gap-4">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() =>
                  setComponent(i, {
                    ...c,
                    batches: [
                      ...(c.batches ?? []),
                      blankBatch(`Batch ${(c.batches ?? []).length + 1}`, 1),
                    ],
                  })
                }
              >
                <Plus />
                {copy.offerings.addBatch}
              </Button>
              {offering && c.kind === 'lecture' && c.id && (c.batches ?? []).length === 1 && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  title={copy.offerings.auto.splitLectureHelp}
                  disabled={splitLecture.isPending}
                  onClick={() =>
                    splitLecture.mutate(
                      { offeringId: offering.id, componentId: c.id as number, parts: 2 },
                      {
                        onSuccess: (o) => {
                          toast.success(copy.offerings.auto.splitDone)
                          onSaved(o)
                        },
                        onError: (e) => toast.error(errorMessage(e)),
                      },
                    )
                  }
                >
                  {copy.offerings.auto.splitLecture}
                </Button>
              )}
              {(c.batches ?? []).length > 1 && (
                <div className="flex items-center gap-2">
                  <Switch
                    id={`chain-${i}`}
                    checked={!!c.chain_batches}
                    onCheckedChange={(v) => setComponent(i, { ...c, chain_batches: v })}
                  />
                  <Label htmlFor={`chain-${i}`} className="font-normal">
                    {copy.offerings.chain}
                  </Label>
                </div>
              )}
              <div className="flex items-center gap-2">
                <Switch
                  id={`hall-${i}`}
                  checked={c.needs_hall ?? true}
                  onCheckedChange={(v) => setComponent(i, { ...c, needs_hall: v })}
                />
                <Label htmlFor={`hall-${i}`} className="font-normal">
                  {copy.offerings.needsHall}
                </Label>
              </div>
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="text-[13px] text-fg-muted">{copy.offerings.requiredFeatures}</span>
              <ChipToggleGroup
                ariaLabel={copy.offerings.requiredFeatures}
                options={(features.data ?? []).map((f) => ({ value: f.key, label: f.label }))}
                value={c.required_features ?? []}
                onChange={(v) => setComponent(i, { ...c, required_features: v })}
              />
            </div>
          </section>
        ))}
        <Button
          type="button"
          variant="outline"
          className="self-start"
          onClick={() => {
            setPreset('custom')
            setDraft({
              ...draft,
              components: [
                ...(draft.components ?? []),
                blankComponent('lecture', [blankBatch('Whole class', 1)]),
              ],
            })
          }}
        >
          <Plus />
          {copy.offerings.addComponent}
        </Button>
      </fieldset>

      <aside
        className="flex flex-col gap-5 lg:sticky lg:top-0 lg:self-start"
        aria-label={copy.offerings.previewTitle}
      >
        <section className="flex flex-col gap-1.5">
          <h3 className="text-[13px] font-medium text-fg-muted">{copy.offerings.previewTitle}</h3>
          <p className="font-medium text-ink">{copy.offerings.previewSessions(sessions.length)}</p>
          {summary && <p className="text-[13px] text-fg-muted tabular">{summary}</p>}
          {preview.data && (
            <p className="text-[13px] text-fg-muted">
              {copy.classes.students(preview.data.headcount)}
              {preview.data.estimated ? ' (estimated)' : ''}
            </p>
          )}
          {(preview.data?.errors ?? []).map((e) => (
            <p key={e} role="alert" className="text-[13px] text-clash-text">
              {e}
            </p>
          ))}
        </section>
        {classLoad && (
          <section className="flex flex-col gap-1.5">
            <h3 className="text-[13px] font-medium text-fg-muted">{copy.offerings.loadTitle}</h3>
            <LoadBar
              used={classLoad.max_periods - oldPeriods + totalPeriods}
              available={classLoad.available_periods}
            />
          </section>
        )}
        <MiniWeek cells={weekCells} caption={copy.offerings.weekPreview} />
        <p className="text-xs text-fg-subtle">{copy.offerings.weekPreviewHelp}</p>
        <div className="flex flex-col gap-2">
          <Button
            disabled={save.isPending || !draft.course_id || (preview.data?.errors ?? []).length > 0}
            onClick={submit}
          >
            {save.isPending ? copy.common.saving : offering ? copy.common.save : copy.offerings.add}
          </Button>
          {offering && (
            <Button variant="destructive" onClick={() => setConfirm(true)}>
              <Trash2 />
              {copy.offerings.deleteOffering}
            </Button>
          )}
        </div>
        {offering?.status && offering.status !== 'ok' && (
          <Badge variant="warning">{copy.offerings.statuses[offering.status]}</Badge>
        )}
      </aside>
      {offering && (
        <ConfirmDialog
          open={confirm}
          onOpenChange={setConfirm}
          title={copy.list.deleteTitle(offering.course_name)}
          body={copy.offerings.deleteBody}
          actionLabel={copy.common.delete}
          destructive
          onConfirm={() =>
            del.mutate(offering.id, {
              onSuccess: () => {
                setConfirm(false)
                onDeleted?.()
              },
              onError: (e) => toast.error(errorMessage(e)),
            })
          }
        />
      )}
    </div>
  )
}
