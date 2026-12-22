/**
 * Teacher profile: title, name (with a duplicate check), short name, designation (sets the
 * priority), affiliation, contact, limits with how strict each is, notes, active.
 * Depends on: features/master/api, components/common (Field, Duplicates, ConfirmDialog).
 */
import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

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
  checkTeacherDuplicates,
  type Match,
  type Teacher,
  useDeleteTeacher,
  useHalls,
  useLookupList,
  useSaveTeacher,
} from '@/features/master/api'
import { anyHallReserved } from '@/features/halls/reserved'
import { ApiError } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

const NONE = '__none'
const STRENGTHS = ['must', 'very_high', 'high', 'medium', 'low'] as const
const LIMITS = [
  ['max_periods_week', copy.teachers.maxWeek],
  ['max_periods_day', copy.teachers.maxDay],
  ['max_consecutive', copy.teachers.maxConsecutive],
  ['max_days_week', copy.teachers.maxDays],
] as const

type Draft = Record<string, string | boolean>

function toDraft(t: Teacher | null): Draft {
  return {
    title: t?.title ?? '',
    full_name: t?.full_name ?? '',
    short_name: t?.short_name ?? '',
    designation: t?.designation || NONE,
    priority: t?.priority ?? 'normal',
    affiliation: t?.affiliation ?? 'department',
    email: t?.email ?? '',
    phone: t?.phone ?? '',
    notes: t?.notes ?? '',
    is_active: t?.is_active ?? true,
    important: t?.important ?? false,
    can_use_reserved_halls: t?.can_use_reserved_halls ?? false,
    ...Object.fromEntries(
      LIMITS.flatMap(([k]) => [
        [k, t?.[k] == null ? '' : String(t[k])],
        [`${k}_strength`, String(t?.[`${k}_strength` as keyof Teacher] ?? 'high')],
      ]),
    ),
  }
}

export function TeacherForm({
  teacher,
  onSaved,
  onDeleted,
  onOpenOther,
}: {
  teacher: Teacher | null
  onSaved: (t: Teacher) => void
  onDeleted?: () => void
  onOpenOther?: (id: number) => void
}) {
  const titles = useLookupList('title')
  const designations = useLookupList('designation')
  const save = useSaveTeacher()
  const del = useDeleteTeacher()
  const showReserved = anyHallReserved(useHalls().data) || !!teacher?.can_use_reserved_halls
  const [d, setD] = useState<Draft>(() => toDraft(teacher))
  const [priorityTouched, setPriorityTouched] = useState(!!teacher)
  const [dupes, setDupes] = useState<Match[]>([])
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [confirmDelete, setConfirmDelete] = useState(false)
  const set = (k: string, v: string | boolean) => setD((x) => ({ ...x, [k]: v }))

  const chooseDesignation = (v: string) => {
    set('designation', v)
    if (!priorityTouched) {
      const p = designations.data?.find((x) => x.key === v)?.data?.priority
      if (typeof p === 'string') set('priority', p)
    }
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!String(d.full_name).trim()) return setErrors({ full_name: copy.common.required })
    const limitErrors: Record<string, string> = {}
    const body: Record<string, unknown> = {
      title: String(d.title).trim(),
      full_name: String(d.full_name).trim(),
      short_name: String(d.short_name).trim(),
      designation: d.designation === NONE ? '' : d.designation,
      priority: d.priority,
      affiliation: d.affiliation,
      email: String(d.email).trim(),
      phone: String(d.phone).trim(),
      notes: d.notes,
      is_active: d.is_active,
      important: d.important,
      can_use_reserved_halls: d.can_use_reserved_halls,
    }
    for (const [k] of LIMITS) {
      const raw = String(d[k]).trim()
      if (raw && !/^\d+$/.test(raw)) limitErrors[k] = copy.hallsQuick.fixRows
      body[k] = raw ? Number(raw) : null
      body[`${k}_strength`] = d[`${k}_strength`]
    }
    setErrors(limitErrors)
    if (Object.keys(limitErrors).length) return
    if (teacher) body.rev = teacher.rev
    save.mutate(
      { id: teacher?.id, body },
      {
        onSuccess: (t) => {
          toast.success(teacher ? copy.common.saved : copy.list.created)
          onSaved(t as Teacher)
        },
        onError: (err) => {
          if (err instanceof ApiError && Object.keys(err.fields).length) setErrors(err.fields)
          else toast.error(errorMessage(err))
        },
      },
    )
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <fieldset className="flex flex-col gap-5">
        <div className="grid gap-4 sm:grid-cols-[140px_1fr]">
          <Field label={copy.teachers.title_} optional>
            <Select
              value={String(d.title) || NONE}
              onValueChange={(v) => set('title', v === NONE ? '' : v)}
            >
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE}>—</SelectItem>
                {(titles.data ?? []).map((t) => (
                  <SelectItem key={t.key} value={t.label}>
                    {t.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <Field
            label={copy.teachers.fullName}
            help={copy.teachers.fullNameHelp}
            error={errors.full_name}
          >
            <Input
              value={String(d.full_name)}
              maxLength={160}
              autoFocus={!teacher}
              onChange={(e) => set('full_name', e.target.value)}
              onBlur={() => {
                const name = String(d.full_name).trim()
                if (name.length > 2)
                  void checkTeacherDuplicates(name, teacher?.id)
                    .then(setDupes)
                    .catch(() => setDupes([]))
              }}
            />
          </Field>
        </div>
        {dupes.length > 0 && onOpenOther && (
          <DuplicateNotice matches={dupes} onOpen={onOpenOther} />
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={copy.teachers.shortName} help={copy.teachers.shortNameHelp} optional>
            <Input
              value={String(d.short_name)}
              maxLength={32}
              onChange={(e) => set('short_name', e.target.value)}
            />
          </Field>
          <Field label={copy.teachers.designation} optional>
            <Select value={String(d.designation)} onValueChange={chooseDesignation}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE}>—</SelectItem>
                {(designations.data ?? []).map((x) => (
                  <SelectItem key={x.key} value={x.key ?? ''}>
                    {x.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <Field label={copy.teachers.priority} help={copy.teachers.priorityHelp}>
            <Select
              value={String(d.priority)}
              onValueChange={(v) => {
                setPriorityTouched(true)
                set('priority', v)
              }}
            >
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(copy.lookups.priorities).map(([k, l]) => (
                  <SelectItem key={k} value={k}>
                    {l}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <Field label={copy.teachers.affiliation}>
            <Select value={String(d.affiliation)} onValueChange={(v) => set('affiliation', v)}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(copy.teachers.affiliations).map(([k, l]) => (
                  <SelectItem key={k} value={k}>
                    {l}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <Field label={copy.teachers.email} optional>
            <Input
              type="email"
              value={String(d.email)}
              onChange={(e) => set('email', e.target.value)}
            />
          </Field>
          <Field label={copy.teachers.phone} optional>
            <Input
              type="tel"
              value={String(d.phone)}
              onChange={(e) => set('phone', e.target.value)}
            />
          </Field>
        </div>

        <fieldset className="flex flex-col gap-3 rounded-lg bg-surface-2 p-4">
          <legend className="sr-only">{copy.teachers.limits}</legend>
          <p className="font-medium text-fg">{copy.teachers.limits}</p>
          <p className="-mt-2 text-[13px] text-fg-subtle">{copy.teachers.limitsHelp}</p>
          {LIMITS.map(([k, label]) => (
            <div key={k} className="grid items-center gap-2 sm:grid-cols-[1fr_90px_190px]">
              <Label htmlFor={`lim-${k}`} className="font-normal">
                {label}
              </Label>
              <Input
                id={`lim-${k}`}
                inputMode="numeric"
                className="tabular"
                value={String(d[k])}
                aria-invalid={errors[k] ? true : undefined}
                onChange={(e) => set(k, e.target.value)}
              />
              <Select
                value={String(d[`${k}_strength`])}
                onValueChange={(v) => set(`${k}_strength`, v)}
              >
                <SelectTrigger
                  className="w-full"
                  aria-label={`${label}: ${copy.teachers.strength}`}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {STRENGTHS.map((s) => (
                    <SelectItem key={s} value={s}>
                      {copy.teachers.strengths[s]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          ))}
        </fieldset>

        <Field label={copy.teachers.notes} optional>
          <Textarea
            value={String(d.notes)}
            rows={2}
            onChange={(e) => set('notes', e.target.value)}
          />
        </Field>
        <div className="flex items-start gap-3">
          <Switch
            id="t-important"
            checked={!!d.important}
            onCheckedChange={(v) => set('important', v)}
          />
          <div>
            <Label htmlFor="t-important">{copy.teachers.important}</Label>
            <p className="text-[13px] text-fg-subtle">{copy.teachers.importantHelp}</p>
          </div>
        </div>
        {showReserved && (
          <div className="flex items-start gap-3">
            <Switch
              id="t-reserved"
              checked={!!d.can_use_reserved_halls}
              onCheckedChange={(v) => set('can_use_reserved_halls', v)}
            />
            <div>
              <Label htmlFor="t-reserved">{copy.teachers.reservedHalls}</Label>
              <p className="text-[13px] text-fg-subtle">{copy.teachers.reservedHallsHelp}</p>
            </div>
          </div>
        )}
        <div className="flex items-center gap-3">
          <Switch
            id="t-active"
            checked={!!d.is_active}
            onCheckedChange={(v) => set('is_active', v)}
          />
          <Label htmlFor="t-active">{copy.teachers.active}</Label>
        </div>
      </fieldset>
      <div className="flex items-center gap-2 border-t border-border pt-4">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? copy.common.saving : teacher ? copy.common.save : copy.teachers.add}
        </Button>
        <div className="flex-1" />
        {teacher && (
          <Button type="button" variant="destructive" onClick={() => setConfirmDelete(true)}>
            <Trash2 />
            {copy.common.delete}
          </Button>
        )}
      </div>
      {teacher && (
        <ConfirmDialog
          open={confirmDelete}
          onOpenChange={setConfirmDelete}
          title={copy.list.deleteTitle(teacher.display_name)}
          body={copy.list.deleteBody}
          actionLabel={copy.common.delete}
          destructive
          busy={del.isPending}
          onConfirm={() =>
            del.mutate(teacher.id, {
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
