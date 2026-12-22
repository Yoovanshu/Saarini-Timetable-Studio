/** Add or edit a programme: name, code, level, length in semesters, colour (1 of 12 tokens). */
import { Check, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Field } from '@/components/common/Field'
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
import { type Programme, useDeleteProgramme, useSaveProgramme } from '@/features/master/api'
import { ApiError } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

export const CAT_BG = [
  '',
  'bg-cat-1',
  'bg-cat-2',
  'bg-cat-3',
  'bg-cat-4',
  'bg-cat-5',
  'bg-cat-6',
  'bg-cat-7',
  'bg-cat-8',
  'bg-cat-9',
  'bg-cat-10',
  'bg-cat-11',
  'bg-cat-12',
]

export function ProgrammeDialog({
  programme,
  open,
  onOpenChange,
}: {
  programme: Programme | null
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const save = useSaveProgramme()
  const del = useDeleteProgramme()
  const [name, setName] = useState(programme?.name ?? '')
  const [code, setCode] = useState(programme?.code ?? '')
  const [level, setLevel] = useState(programme?.level ?? 'pg')
  const [duration, setDuration] = useState(String(programme?.duration_semesters ?? 4))
  const [colour, setColour] = useState<number | null>(programme?.colour ?? null)
  const [rank, setRank] = useState(programme?.rank_courses ?? false)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [confirmDelete, setConfirmDelete] = useState(false)

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const local: Record<string, string> = {}
    if (!name.trim()) local.name = copy.common.required
    if (!code.trim()) local.code = copy.common.required
    setErrors(local)
    if (Object.keys(local).length) return
    const body: Record<string, unknown> = {
      name: name.trim(),
      code: code.trim(),
      level,
      duration_semesters: Number(duration) || 4,
      colour,
      rank_courses: rank,
    }
    if (programme) body.rev = programme.rev
    save.mutate(
      { id: programme?.id, body },
      {
        onSuccess: () => {
          toast.success(programme ? copy.common.saved : copy.list.created)
          onOpenChange(false)
        },
        onError: (err) => {
          if (err instanceof ApiError && Object.keys(err.fields).length) setErrors(err.fields)
          else toast.error(errorMessage(err))
        },
      },
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{programme ? programme.name : copy.programmes.add}</DialogTitle>
        </DialogHeader>
        <form id="programme-form" onSubmit={submit} className="flex flex-col gap-4">
          <Field label={copy.programmes.name} error={errors.name}>
            <Input
              value={name}
              maxLength={160}
              onChange={(e) => setName(e.target.value)}
              autoFocus
            />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label={copy.programmes.code} help={copy.programmes.codeHelp} error={errors.code}>
              <Input value={code} maxLength={32} onChange={(e) => setCode(e.target.value)} />
            </Field>
            <Field label={copy.programmes.duration}>
              <Input
                inputMode="numeric"
                value={duration}
                onChange={(e) => setDuration(e.target.value)}
              />
            </Field>
          </div>
          <Field label={copy.programmes.level}>
            <Select value={level} onValueChange={setLevel}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(copy.programmes.levels).map(([k, l]) => (
                  <SelectItem key={k} value={k}>
                    {l}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <div className="flex items-start gap-3">
            <Switch id="programme-rank" checked={rank} onCheckedChange={setRank} />
            <div>
              <Label htmlFor="programme-rank">{copy.programmes.rankCourses}</Label>
              <p className="text-[13px] text-fg-subtle">{copy.programmes.rankCoursesHelp}</p>
            </div>
          </div>
          <fieldset>
            <legend className="mb-2 text-sm font-medium">{copy.programmes.colour}</legend>
            <div
              className="flex flex-wrap gap-2"
              role="radiogroup"
              aria-label={copy.programmes.colour}
            >
              {Array.from({ length: 12 }, (_, i) => i + 1).map((c) => (
                <button
                  key={c}
                  type="button"
                  role="radio"
                  aria-checked={colour === c}
                  aria-label={`${copy.programmes.colour} ${c}`}
                  onClick={() => setColour(c)}
                  className={cn(
                    'grid size-8 place-items-center rounded-full text-primary-fg',
                    CAT_BG[c],
                    colour === c && 'ring-2 ring-focus ring-offset-2',
                  )}
                >
                  {colour === c && <Check className="size-4" aria-hidden />}
                </button>
              ))}
            </div>
          </fieldset>
        </form>
        <DialogFooter>
          {programme && (
            <Button
              variant="destructive"
              className="mr-auto"
              onClick={() => setConfirmDelete(true)}
            >
              <Trash2 />
              {copy.common.delete}
            </Button>
          )}
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            {copy.common.cancel}
          </Button>
          <Button type="submit" form="programme-form" disabled={save.isPending}>
            {programme ? copy.common.save : copy.programmes.add}
          </Button>
        </DialogFooter>
        {programme && (
          <ConfirmDialog
            open={confirmDelete}
            onOpenChange={setConfirmDelete}
            title={copy.list.deleteTitle(programme.name)}
            body={copy.list.deleteBody}
            actionLabel={copy.common.delete}
            destructive
            onConfirm={() =>
              del.mutate(programme.id, {
                onSuccess: () => {
                  setConfirmDelete(false)
                  onOpenChange(false)
                },
                onError: (er) => toast.error(errorMessage(er)),
              })
            }
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
