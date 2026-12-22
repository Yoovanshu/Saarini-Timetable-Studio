/**
 * Rules & preferences (spec 11.4): rules as sentences (add, edit, switch off, delete) with
 * common presets; "what matters most" importance for each soft goal; generation settings
 * (place as many as possible, capacity tolerance); run-together (sync) groups; and the
 * department-wide availability painter.
 * Depends on: features/rules/{api,RuleEditor}, timetable/api (board for batch names).
 */
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { AvailabilityPainter } from '@/components/common/AvailabilityPainter'
import { Combobox } from '@/components/common/Combobox'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Field } from '@/components/common/Field'
import { PageHeader } from '@/components/common/PageHeader'
import { Panel } from '@/components/common/Panel'
import { Loading } from '@/components/common/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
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
import { Switch } from '@/components/ui/switch'
import { useProgrammes } from '@/features/master/api'
import { useTutorialGroups } from '@/features/offerings/groups-api'
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { useBoard } from '@/features/timetable/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

import {
  type Rule,
  type SyncGroup,
  useRuleMutations,
  useRules,
  useSaveSolverSettings,
  useSolverSettings,
  useSyncGroups,
  useSyncMutations,
} from './api'
import { countChoices, draftFromRule, type RuleDraft, visibleGoals } from './draft'
import { RuleEditor } from './RuleEditor'

const LEVELS = [0, 1, 5, 25, 100]
const BLANK: RuleDraft = {
  type: 'time_window',
  kind: 'class',
  ids: [],
  strength: 'high',
  params: {},
  note: '',
}
const PRESETS: Record<string, RuleDraft> = {
  startLate: {
    type: 'time_window',
    kind: 'programme',
    ids: [],
    strength: 'high',
    params: { earliest: 3 },
    note: '',
  },
  finishEarly: {
    type: 'time_window',
    kind: 'programme',
    ids: [],
    strength: 'high',
    params: { latest: 6 },
    note: '',
  },
  freeSlot: {
    type: 'free_period',
    kind: 'everyone',
    ids: [],
    strength: 'must',
    params: { days: [2], periods: [9, 10] },
    note: '',
  },
  maxDay: {
    type: 'max_periods_day',
    kind: 'class',
    ids: [],
    strength: 'high',
    params: { n: 6 },
    note: '',
  },
}

function nearestLevel(w: number): number {
  return LEVELS.reduce((best, l, i) => (Math.abs(l - w) < Math.abs(LEVELS[best] - w) ? i : best), 0)
}

function RulesList() {
  const { term } = useCurrentTerm()
  const rules = useRules(term?.id)
  const m = useRuleMutations(term?.id)
  const [editing, setEditing] = useState<{ rule: Rule | null; draft: RuleDraft; n: number } | null>(
    null,
  )
  const [deleting, setDeleting] = useState<Rule | null>(null)
  const open = (rule: Rule | null, draft: RuleDraft) =>
    setEditing({ rule, draft, n: (editing?.n ?? 0) + 1 })
  return (
    <Panel
      title={copy.rules.listTitle}
      actions={
        <Button onClick={() => open(null, BLANK)}>
          <Plus />
          {copy.rules.add}
        </Button>
      }
    >
      {rules.isLoading ? (
        <Loading />
      ) : (rules.data ?? []).length === 0 ? (
        <p className="text-fg-muted">{copy.rules.empty}</p>
      ) : (
        <ul className="flex flex-col">
          {(rules.data ?? []).map((r) => (
            <li
              key={r.id}
              className="flex items-center gap-3 border-b border-border py-2.5 last:border-b-0"
            >
              <Switch
                checked={r.is_enabled}
                aria-label={`${copy.rules.enabled}: ${r.sentence}`}
                onCheckedChange={(on) =>
                  m.save.mutate(
                    {
                      id: r.id,
                      rev: r.rev,
                      body: { ...draftToBody(draftFromRule(r)), is_enabled: on },
                    },
                    { onError: (e) => toast.error(errorMessage(e)) },
                  )
                }
              />
              <span className={cn('flex-1', !r.is_enabled && 'text-fg-subtle line-through')}>
                {r.sentence}
                {r.note && <span className="block text-xs text-fg-muted">{r.note}</span>}
              </span>
              <Badge variant={r.strength === 'must' ? 'default' : 'neutral'}>
                {copy.rules.strengths[r.strength]}
              </Badge>
              <>
                <Button
                  variant="subtle"
                  size="icon-sm"
                  aria-label={`${copy.common.edit}: ${r.sentence}`}
                  onClick={() => open(r, draftFromRule(r))}
                >
                  <Pencil />
                </Button>
                <Button
                  variant="subtle"
                  size="icon-sm"
                  aria-label={`${copy.common.delete}: ${r.sentence}`}
                  onClick={() => setDeleting(r)}
                >
                  <Trash2 />
                </Button>
              </>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-5 flex flex-col gap-2">
        <h3 className="text-[13px] font-medium text-fg-muted">{copy.rules.presetsTitle}</h3>
        <div className="flex flex-wrap gap-2">
          {Object.entries(PRESETS).map(([k, draft]) => (
            <Button key={k} variant="outline" size="sm" onClick={() => open(null, draft)}>
              {copy.rules.presets[k]}
            </Button>
          ))}
        </div>
      </div>
      {editing && (
        <RuleEditor
          key={editing.n}
          open
          onOpenChange={(o) => !o && setEditing(null)}
          rule={editing.rule}
          initial={editing.draft}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={copy.rules.deleteTitle}
        body={copy.rules.deleteBody}
        actionLabel={copy.common.delete}
        destructive
        onConfirm={() =>
          deleting &&
          m.remove.mutate(deleting.id, {
            onSuccess: () => setDeleting(null),
            onError: (e) => toast.error(errorMessage(e)),
          })
        }
      />
    </Panel>
  )
}

function draftToBody(d: RuleDraft) {
  return {
    type: d.type,
    scope: { kind: d.kind as 'everyone', ids: d.ids },
    params: d.params,
    strength: d.strength as 'must',
    note: d.note,
  }
}

function WeightsPanel() {
  const { term } = useCurrentTerm()
  const settings = useSolverSettings(term?.id)
  const save = useSaveSolverSettings(term?.id)
  const tmpl = useTimeTemplate(term?.id)
  const programmes = useProgrammes()
  const autoGroups = useTutorialGroups(term?.id)
  // Opt-in: the tutorial and cabin settings show only when a course makes its groups
  // automatically or a programme has "Core courses first" on.
  const usesMcom =
    (autoGroups.data?.components.length ?? 0) > 0 ||
    (programmes.data ?? []).some((p) => p.rank_courses)
  const periods = (tmpl.data?.periods ?? []) as { index: number; label: string }[]
  const data = settings.data
  if (!data) return <Loading />
  const put = (
    patch: Partial<{
      weights: Record<string, number>
      allow_unplaced: boolean
      capacity_tolerance: number
      tutorial_max: number
      cabin_max: number
      cabin_usual: number
      min_elective_size: number
      tutorial_priority: number
      rank_teachers: boolean
      activity_from: number
      max_student_gap: number
      max_teacher_gap: number
      teacher_break_after: number
      teacher_run_max: number
      teacher_day_soft: number
    }>,
  ) =>
    save.mutate(
      {
        rev: data.rev,
        weights: data.weights,
        allow_unplaced: data.allow_unplaced,
        capacity_tolerance: data.capacity_tolerance,
        seed: data.seed,
        tutorial_max: data.tutorial_max,
        cabin_max: data.cabin_max,
        cabin_usual: data.cabin_usual,
        min_elective_size: data.min_elective_size,
        tutorial_priority: data.tutorial_priority,
        rank_teachers: data.rank_teachers,
        activity_from: data.activity_from,
        max_student_gap: data.max_student_gap,
        max_teacher_gap: data.max_teacher_gap,
        teacher_break_after: data.teacher_break_after,
        teacher_run_max: data.teacher_run_max,
        teacher_day_soft: data.teacher_day_soft,
        ...patch,
      },
      { onError: (e) => toast.error(errorMessage(e)) },
    )
  return (
    <Panel title={copy.rules.weightsTitle} description={copy.rules.weightsIntro}>
      <ul className="flex flex-col">
        {visibleGoals(Object.keys(data.defaults), data).map((goal) => {
          const level = nearestLevel(data.weights[goal] ?? 0)
          return (
            <li
              key={goal}
              className="flex flex-wrap items-center gap-3 border-b border-border py-2 last:border-b-0"
            >
              <span className="min-w-64 flex-1 text-fg">{copy.rules.goals[goal] ?? goal}</span>
              <div
                role="radiogroup"
                aria-label={copy.rules.goals[goal] ?? goal}
                className="inline-flex rounded-full bg-surface-3 p-0.5"
              >
                {copy.rules.weightLevels.map((label, i) => (
                  <button
                    key={label}
                    type="button"
                    role="radio"
                    aria-checked={i === level}
                    disabled={save.isPending}
                    onClick={() => put({ weights: { ...data.weights, [goal]: LEVELS[i] } })}
                    className={cn(
                      'h-7 rounded-full px-2.5 text-xs font-medium text-fg-muted',
                      i === level ? 'bg-surface text-ink shadow-1' : 'hover:text-fg',
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </li>
          )
        })}
      </ul>
      <div className="mt-5 flex flex-wrap items-start gap-8">
        <div className="flex items-start gap-2">
          <Switch
            id="allow-unplaced"
            checked={data.allow_unplaced}
            onCheckedChange={(v) => put({ allow_unplaced: v })}
          />
          <Label htmlFor="allow-unplaced" className="flex flex-col items-start font-normal">
            {copy.rules.allowUnplaced}
            <span className="text-xs text-fg-muted">{copy.rules.allowUnplacedHelp}</span>
          </Label>
        </div>
        <Field label={copy.rules.tolerance} help={copy.rules.toleranceHelp}>
          <Select
            value={String(data.capacity_tolerance)}
            onValueChange={(v) => put({ capacity_tolerance: Number(v) })}
          >
            <SelectTrigger className="w-32">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(copy.rules.toleranceOptions).map(([k, l]) => (
                <SelectItem key={k} value={String(Number(k))}>
                  {l}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <div className="flex items-start gap-2">
          <Switch
            id="rank-teachers"
            checked={data.rank_teachers}
            onCheckedChange={(v) => put({ rank_teachers: v })}
          />
          <Label htmlFor="rank-teachers" className="flex max-w-sm flex-col items-start font-normal">
            {copy.rules.rankTeachers}
            <span className="text-xs text-fg-muted">{copy.rules.rankTeachersHelp}</span>
          </Label>
        </div>
        <Field label={copy.rules.studentWaitTitle} help={copy.rules.studentWaitHelp}>
          <Select
            value={String(data.max_student_gap)}
            onValueChange={(v) => put({ max_student_gap: Number(v) })}
          >
            <SelectTrigger className="w-40">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="0">{copy.rules.studentWaitOff}</SelectItem>
              {[1, 2, 3, 4].map((n) => (
                <SelectItem key={n} value={String(n)}>
                  {copy.rules.studentWaitOption(n)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <Field label={copy.rules.teacherWaitTitle} help={copy.rules.teacherWaitHelp}>
          <Select
            value={String(data.max_teacher_gap)}
            onValueChange={(v) => put({ max_teacher_gap: Number(v) })}
          >
            <SelectTrigger className="w-40">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="0">{copy.rules.teacherWaitOff}</SelectItem>
              {[1, 2, 3, 4].map((n) => (
                <SelectItem key={n} value={String(n)}>
                  {copy.rules.studentWaitOption(n)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        {(
          [
            ['teacher_break_after', copy.rules.teacherBreakTitle, copy.rules.teacherBreakHelp],
            ['teacher_run_max', copy.rules.teacherRunMaxTitle, copy.rules.teacherRunMaxHelp],
            ['teacher_day_soft', copy.rules.teacherDayTitle, copy.rules.teacherDayHelp],
          ] as const
        ).map(([key, label, help]) => (
          <Field key={key} label={label} help={help}>
            <Select value={String(data[key] ?? 0)} onValueChange={(v) => put({ [key]: Number(v) })}>
              <SelectTrigger className="w-40">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="0">{copy.rules.teacherCountOff}</SelectItem>
                {countChoices(data[key] ?? 0).map((n) => (
                  <SelectItem key={n} value={String(n)}>
                    {copy.rules.teacherCountOption(n)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
        ))}
        <Field label={copy.rules.activityTitle} help={copy.rules.activityHelp}>
          <Select
            value={String(data.activity_from)}
            onValueChange={(v) => put({ activity_from: Number(v) })}
          >
            <SelectTrigger className="w-32">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="0">{copy.rules.activityOff}</SelectItem>
              {periods.map((p) => (
                <SelectItem key={p.index} value={String(p.index)}>
                  {p.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      </div>
      {usesMcom && (
        <section className="mt-8 border-t border-border pt-5" aria-label={copy.rules.mcomTitle}>
          <h3 className="font-medium text-ink">{copy.rules.mcomTitle}</h3>
          <p className="mb-4 text-[13px] text-fg-muted">{copy.rules.mcomHelp}</p>
          <div className="mb-5 flex flex-wrap items-center gap-3">
            <span className="min-w-64 flex-1 text-fg">
              {copy.rules.tutorialPriority}
              <span className="block text-xs text-fg-muted">{copy.rules.tutorialPriorityHelp}</span>
            </span>
            <div
              role="radiogroup"
              aria-label={copy.rules.tutorialPriority}
              className="inline-flex rounded-full bg-surface-3 p-0.5"
            >
              {copy.rules.tutorialLevels.map((label, i) => (
                <button
                  key={label}
                  type="button"
                  role="radio"
                  aria-checked={i + 1 === data.tutorial_priority}
                  disabled={save.isPending}
                  onClick={() => put({ tutorial_priority: i + 1 })}
                  className={cn(
                    'h-7 rounded-full px-2.5 text-xs font-medium text-fg-muted',
                    i + 1 === data.tutorial_priority
                      ? 'bg-surface text-ink shadow-1'
                      : 'hover:text-fg',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <div className="flex flex-wrap items-start gap-6">
            {(
              [
                ['tutorial_max', copy.rules.tutorialMax, copy.rules.tutorialMaxHelp],
                ['cabin_usual', copy.rules.cabinUsual, copy.rules.cabinUsualHelp],
                ['cabin_max', copy.rules.cabinMax, copy.rules.cabinMaxHelp],
                ['min_elective_size', copy.rules.minElective, copy.rules.minElectiveHelp],
              ] as const
            ).map(([key, label, help]) => (
              <Field key={key} label={label} help={help}>
                <Input
                  key={`${key}-${data[key]}`}
                  className="w-24 tabular"
                  inputMode="numeric"
                  defaultValue={String(data[key])}
                  onBlur={(e) => {
                    const n = Number(e.target.value.replace(/\D/g, ''))
                    if (e.target.value.trim() && n !== data[key]) put({ [key]: n })
                  }}
                />
              </Field>
            ))}
          </div>
        </section>
      )}
    </Panel>
  )
}

function SyncPanel() {
  const { term } = useCurrentTerm()
  const groups = useSyncGroups(term?.id)
  const m = useSyncMutations(term?.id)
  const board = useBoard(term?.id)
  const [editing, setEditing] = useState<SyncGroup | 'new' | null>(null)
  const [deleting, setDeleting] = useState<SyncGroup | null>(null)
  const [name, setName] = useState('')
  const [batches, setBatches] = useState<number[]>([])
  const [strength, setStrength] = useState('must')
  const cohortName = new Map((board.data?.cohorts ?? []).map((c) => [c.id, c.name]))
  const batchLabel = new Map<number, string>()
  for (const s of board.data?.sessions ?? [])
    if (!batchLabel.has(s.batch_id))
      batchLabel.set(
        s.batch_id,
        `${s.label} · ${s.cohort_ids.map((c) => cohortName.get(c) ?? '').join(', ')}`,
      )
  const openEditor = (g: SyncGroup | 'new') => {
    setName(g === 'new' ? '' : g.name)
    setBatches(g === 'new' ? [] : g.batch_ids)
    setStrength(g === 'new' ? 'must' : g.strength)
    setEditing(g)
  }
  return (
    <Panel
      title={copy.rules.syncTitle}
      description={copy.rules.syncIntro}
      actions={
        <Button variant="outline" onClick={() => openEditor('new')}>
          <Plus />
          {copy.rules.syncAdd}
        </Button>
      }
    >
      {(groups.data ?? []).length === 0 ? (
        <p className="text-fg-muted">{copy.rules.syncEmpty}</p>
      ) : (
        <ul className="flex flex-col">
          {(groups.data ?? []).map((g) => (
            <li
              key={g.id}
              className="flex items-center gap-3 border-b border-border py-2.5 last:border-b-0"
            >
              <span className="flex-1">
                <span className="font-medium text-ink">{g.name}</span>
                <span className="block text-xs text-fg-muted">
                  {g.batch_ids.map((b) => batchLabel.get(b) ?? b).join('; ')}
                </span>
              </span>
              <Badge variant={g.strength === 'must' ? 'default' : 'neutral'}>
                {copy.rules.strengths[g.strength]}
              </Badge>
              <>
                <Button
                  variant="subtle"
                  size="icon-sm"
                  aria-label={`${copy.common.edit} ${g.name}`}
                  onClick={() => openEditor(g)}
                >
                  <Pencil />
                </Button>
                <Button
                  variant="subtle"
                  size="icon-sm"
                  aria-label={`${copy.common.delete} ${g.name}`}
                  onClick={() => setDeleting(g)}
                >
                  <Trash2 />
                </Button>
              </>
            </li>
          ))}
        </ul>
      )}
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{copy.rules.syncTitle}</DialogTitle>
          </DialogHeader>
          <div className="flex flex-col gap-4">
            <Field label={copy.rules.syncName}>
              <Input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
            </Field>
            <div className="flex flex-col gap-1.5">
              <span className="text-[13px] font-medium">{copy.rules.syncBatches}</span>
              <ul className="flex flex-col gap-1">
                {batches.map((b) => (
                  <li
                    key={b}
                    className="flex items-center gap-2 rounded-md bg-surface-2 px-2 py-1 text-[13px]"
                  >
                    <span className="flex-1">{batchLabel.get(b) ?? b}</span>
                    <Button
                      variant="subtle"
                      size="icon-xs"
                      aria-label={copy.common.remove}
                      onClick={() => setBatches(batches.filter((x) => x !== b))}
                    >
                      <Trash2 />
                    </Button>
                  </li>
                ))}
              </ul>
              <Combobox
                ariaLabel={copy.rules.syncPick}
                placeholder={copy.rules.syncPick}
                options={[...batchLabel]
                  .filter(([id]) => !batches.includes(id))
                  .map(([id, label]) => ({ value: String(id), label }))}
                value={null}
                onChange={(v) => v && setBatches([...batches, Number(v)])}
              />
            </div>
            <Field label={copy.rules.how}>
              <Select value={strength} onValueChange={setStrength}>
                <SelectTrigger className="w-60">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {['must', 'high', 'medium', 'low'].map((s) => (
                    <SelectItem key={s} value={s}>
                      {copy.rules.strengths[s]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          </div>
          <DialogFooter>
            <Button variant="subtle" onClick={() => setEditing(null)}>
              {copy.common.cancel}
            </Button>
            <Button
              disabled={!name.trim() || batches.length < 2 || m.save.isPending}
              onClick={() =>
                m.save.mutate(
                  {
                    id: editing === 'new' ? undefined : editing?.id,
                    rev: editing === 'new' ? undefined : editing?.rev,
                    body: { name: name.trim(), batch_ids: batches, strength: strength as 'must' },
                  },
                  {
                    onSuccess: () => setEditing(null),
                    onError: (e) => toast.error(errorMessage(e)),
                  },
                )
              }
            >
              {copy.common.save}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={copy.rules.syncDeleteTitle}
        body={copy.rules.syncDeleteBody}
        actionLabel={copy.common.delete}
        destructive
        onConfirm={() =>
          deleting &&
          m.remove.mutate(deleting.id, {
            onSuccess: () => setDeleting(null),
            onError: (e) => toast.error(errorMessage(e)),
          })
        }
      />
    </Panel>
  )
}

export function RulesPage() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={copy.rules.title} description={copy.rules.intro} />
      <RulesList />
      <WeightsPanel />
      <SyncPanel />
      <Panel title={copy.rules.departmentTitle} description={copy.rules.departmentIntro}>
        <AvailabilityPainter ownerType="department" ownerId={0} />
      </Panel>
    </div>
  )
}
