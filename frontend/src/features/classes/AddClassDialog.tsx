/** Add a class: programme, semester, and either a strength or a list of sections. */
import { Plus, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useProgrammes } from '@/features/master/api'
import { ApiError } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { useCreateCohort } from './api'

export function AddClassDialog({
  termId,
  open,
  onOpenChange,
  onCreated,
  programmeId,
}: {
  termId: number
  open: boolean
  onOpenChange: (o: boolean) => void
  onCreated: (id: number) => void
  programmeId?: number
}) {
  const programmes = useProgrammes()
  const create = useCreateCohort(termId)
  const [prog, setProg] = useState(programmeId ? String(programmeId) : '')
  const [sem, setSem] = useState('1')
  const [strength, setStrength] = useState('')
  const [sections, setSections] = useState<{ name: string; strength: string }[]>([])
  const [errors, setErrors] = useState<Record<string, string>>({})
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    create.mutate(
      {
        programme_id: Number(prog),
        semester: Number(sem),
        strength: Number(strength) || 0,
        sections: sections.map((s) => ({
          name: s.name.trim(),
          strength: Number(s.strength) || 0,
          id: null,
        })),
        notes: '',
      },
      {
        onSuccess: (c) => {
          toast.success(copy.list.created)
          onOpenChange(false)
          onCreated(c.id)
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
          <DialogTitle>{copy.classes.add}</DialogTitle>
        </DialogHeader>
        <form id="add-class" onSubmit={submit} className="flex flex-col gap-4">
          <Field label={copy.classes.programme}>
            <Select value={prog} onValueChange={setProg}>
              <SelectTrigger className="w-full">
                <SelectValue placeholder={copy.combobox.placeholder} />
              </SelectTrigger>
              <SelectContent>
                {(programmes.data ?? []).map((p) => (
                  <SelectItem key={p.id} value={String(p.id)}>
                    {p.code} ({p.name})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <Field label={copy.classes.semester} error={errors.semester}>
            <Input
              inputMode="numeric"
              className="w-24"
              value={sem}
              onChange={(e) => setSem(e.target.value)}
            />
          </Field>
          {sections.length === 0 && (
            <Field label={copy.classes.strength} help={copy.classes.strengthHelp}>
              <Input
                inputMode="numeric"
                className="w-28 tabular"
                value={strength}
                onChange={(e) => setStrength(e.target.value)}
              />
            </Field>
          )}
          <fieldset className="flex flex-col gap-2">
            <legend className="text-sm font-medium">{copy.classes.sections}</legend>
            {sections.map((s, i) => (
              <div key={i} className="flex items-center gap-2">
                <Input
                  className="w-20"
                  value={s.name}
                  aria-label={`${copy.classes.sectionName} ${i + 1}`}
                  onChange={(e) =>
                    setSections(
                      sections.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)),
                    )
                  }
                />
                <Input
                  className="w-24 tabular"
                  inputMode="numeric"
                  placeholder={copy.classes.strength}
                  value={s.strength}
                  aria-label={`${copy.classes.strength} ${i + 1}`}
                  onChange={(e) =>
                    setSections(
                      sections.map((x, j) => (j === i ? { ...x, strength: e.target.value } : x)),
                    )
                  }
                />
                <Button
                  type="button"
                  variant="subtle"
                  size="icon-sm"
                  aria-label={`${copy.common.remove} ${s.name}`}
                  onClick={() => setSections(sections.filter((_, j) => j !== i))}
                >
                  <X />
                </Button>
              </div>
            ))}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="self-start"
              onClick={() =>
                setSections([
                  ...sections,
                  { name: String.fromCharCode(65 + sections.length), strength: '' },
                ])
              }
            >
              <Plus />
              {copy.classes.addSection}
            </Button>
          </fieldset>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            {copy.common.cancel}
          </Button>
          <Button type="submit" form="add-class" disabled={!prog || !sem || create.isPending}>
            {copy.classes.add}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
