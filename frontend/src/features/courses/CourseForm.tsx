/**
 * Course catalogue entry: code, name, short name, type, programme and semester (for filtering
 * and cloning), credits, weekly lecture/tutorial/practical periods, how lectures are split,
 * required hall features, notes, in use. Depends on: features/master/api, components/common.
 */
import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ChipToggleGroup } from '@/components/common/ChipToggleGroup'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { DuplicateNotice } from '@/components/common/Duplicates'
import { Field } from '@/components/common/Field'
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
import { Textarea } from '@/components/ui/textarea'
import {
  checkCourseDuplicates,
  type Course,
  type Match,
  useDeleteCourse,
  useLookupList,
  useProgrammes,
  useSaveCourse,
} from '@/features/master/api'
import { ApiError } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

const NONE = '__none'
export const BLOCK_PATTERNS = [
  'auto',
  '1',
  '2',
  '2+1',
  '2+2',
  '1+1',
  '1+1+1',
  '3',
  '2+2+1',
  '2+2+2',
]

function intOrNull(v: string): number | null {
  return v.trim() === '' ? null : Number(v)
}

export function CourseForm({
  course,
  onSaved,
  onDeleted,
  onOpenOther,
}: {
  course: Course | null
  onSaved: (c: Course) => void
  onDeleted?: () => void
  onOpenOther?: (id: number) => void
}) {
  const types = useLookupList('course_type')
  const features = useLookupList('hall_feature')
  const programmes = useProgrammes()
  const save = useSaveCourse()
  const del = useDeleteCourse()
  const hint = (course?.programme_hints ?? [])[0] as
    { programme_id?: number; semester?: number } | undefined
  const [code, setCode] = useState(course?.code ?? '')
  const [name, setName] = useState(course?.name ?? '')
  const [short, setShort] = useState(course?.short_name ?? '')
  const [type, setType] = useState(course?.type || NONE)
  const [programme, setProgramme] = useState(hint?.programme_id ? String(hint.programme_id) : NONE)
  const [semester, setSemester] = useState(hint?.semester ? String(hint.semester) : '')
  const [credits, setCredits] = useState(course?.credits == null ? '' : String(course.credits))
  const [lec, setLec] = useState(
    course?.default_lecture_periods == null ? '' : String(course.default_lecture_periods),
  )
  const [tut, setTut] = useState(
    course?.default_tutorial_periods == null ? '' : String(course.default_tutorial_periods),
  )
  const [prac, setPrac] = useState(
    course?.default_practical_periods == null ? '' : String(course.default_practical_periods),
  )
  const [pattern, setPattern] = useState(course?.default_block_pattern ?? 'auto')
  const [feats, setFeats] = useState<string[]>(course?.required_features ?? [])
  const [notes, setNotes] = useState(course?.notes ?? '')
  const [active, setActive] = useState(course?.is_active ?? true)
  const [dupes, setDupes] = useState<Match[]>([])
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [confirmDelete, setConfirmDelete] = useState(false)

  const check = () => {
    if (name.trim().length > 2 || code.trim())
      void checkCourseDuplicates(name.trim(), code.trim() || null, course?.id)
        .then(setDupes)
        .catch(() => setDupes([]))
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const local: Record<string, string> = {}
    if (!name.trim()) local.name = copy.common.required
    for (const [k, v] of [
      ['lecture', lec],
      ['tutorial', tut],
      ['practical', prac],
      ['semester', semester],
    ] as const)
      if (v.trim() && !/^\d+$/.test(v.trim())) local[k] = copy.hallsQuick.fixRows
    setErrors(local)
    if (Object.keys(local).length) return
    const body: Record<string, unknown> = {
      code: code.trim() || null,
      name: name.trim(),
      short_name: short.trim(),
      type: type === NONE ? '' : type,
      credits: credits.trim() ? Number(credits) : null,
      default_lecture_periods: intOrNull(lec),
      default_tutorial_periods: intOrNull(tut),
      default_practical_periods: intOrNull(prac),
      default_block_pattern: pattern,
      required_features: feats,
      notes,
      is_active: active,
      programme_hints:
        programme === NONE
          ? []
          : [{ programme_id: Number(programme), semester: intOrNull(semester) }],
    }
    if (course) body.rev = course.rev
    save.mutate(
      { id: course?.id, body },
      {
        onSuccess: (c) => {
          toast.success(course ? copy.common.saved : copy.list.created)
          onSaved(c as Course)
        },
        onError: (err) => {
          if (err instanceof ApiError && Object.keys(err.fields).length) setErrors(err.fields)
          else toast.error(errorMessage(err))
        },
      },
    )
  }

  const num = (label: string, value: string, set: (v: string) => void, err?: string) => (
    <Field label={label} error={err} optional>
      <Input
        inputMode="numeric"
        className="tabular"
        value={value}
        onChange={(e) => set(e.target.value)}
      />
    </Field>
  )

  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <fieldset className="flex flex-col gap-5">
        <div className="grid gap-4 sm:grid-cols-[150px_1fr]">
          <Field label={copy.courses.code} error={errors.code} optional>
            <Input
              value={code}
              maxLength={32}
              onChange={(e) => setCode(e.target.value)}
              onBlur={check}
            />
          </Field>
          <Field label={copy.courses.name} error={errors.name}>
            <Input
              value={name}
              maxLength={200}
              autoFocus={!course}
              onChange={(e) => setName(e.target.value)}
              onBlur={check}
            />
          </Field>
        </div>
        {dupes.length > 0 && onOpenOther && (
          <DuplicateNotice matches={dupes} person={false} onOpen={onOpenOther} />
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={copy.courses.shortName} help={copy.courses.shortNameHelp} optional>
            <Input value={short} maxLength={60} onChange={(e) => setShort(e.target.value)} />
          </Field>
          <Field label={copy.courses.type} optional>
            <Select value={type} onValueChange={setType}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE}>—</SelectItem>
                {(types.data ?? []).map((t) => (
                  <SelectItem key={t.key} value={t.key ?? ''}>
                    {t.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <Field label={copy.courses.programme} optional>
            <Select value={programme} onValueChange={setProgramme}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE}>—</SelectItem>
                {(programmes.data ?? []).map((p) => (
                  <SelectItem key={p.id} value={String(p.id)}>
                    {p.code} ({p.name})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <div className="grid grid-cols-2 gap-4">
            {num(copy.courses.semester, semester, setSemester, errors.semester)}
            <Field label={copy.courses.credits} optional>
              <Input
                inputMode="decimal"
                className="tabular"
                value={credits}
                onChange={(e) => setCredits(e.target.value)}
              />
            </Field>
          </div>
        </div>
        <fieldset className="rounded-lg bg-surface-2 p-4">
          <legend className="sr-only">{copy.courses.periods}</legend>
          <p className="mb-3 font-medium">{copy.courses.periods}</p>
          <div className="grid grid-cols-3 gap-4">
            {num(copy.courses.lecture, lec, setLec, errors.lecture)}
            {num(copy.courses.tutorial, tut, setTut, errors.tutorial)}
            {num(copy.courses.practical, prac, setPrac, errors.practical)}
          </div>
          <div className="mt-4">
            <Field label={copy.courses.blockPattern} help={copy.courses.blockPatternHelp}>
              <Select value={pattern} onValueChange={setPattern}>
                <SelectTrigger className="w-48">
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
          </div>
        </fieldset>
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">{copy.courses.features}</span>
          <ChipToggleGroup
            ariaLabel={copy.courses.features}
            options={(features.data ?? []).map((f) => ({ value: f.key ?? '', label: f.label }))}
            value={feats}
            onChange={setFeats}
          />
        </div>
        <Field label={copy.courses.notes} optional>
          <Textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="flex items-center gap-3">
          <Switch id="c-active" checked={active} onCheckedChange={setActive} />
          <Label htmlFor="c-active">{copy.courses.active}</Label>
        </div>
      </fieldset>
      <div className="flex items-center gap-2 border-t border-border pt-4">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? copy.common.saving : course ? copy.common.save : copy.courses.add}
        </Button>
        <div className="flex-1" />
        {course && (
          <Button type="button" variant="destructive" onClick={() => setConfirmDelete(true)}>
            <Trash2 />
            {copy.common.delete}
          </Button>
        )}
      </div>
      {course && (
        <ConfirmDialog
          open={confirmDelete}
          onOpenChange={setConfirmDelete}
          title={copy.list.deleteTitle(course.name)}
          body={copy.list.deleteBody}
          actionLabel={copy.common.delete}
          destructive
          busy={del.isPending}
          onConfirm={() =>
            del.mutate(course.id, {
              onSuccess: () => {
                toast.success(copy.list.deleted)
                setConfirmDelete(false)
                onDeleted?.()
              },
              onError: (er) => toast.error(errorMessage(er)),
            })
          }
        />
      )}
    </form>
  )
}
