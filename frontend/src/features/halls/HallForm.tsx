/**
 * Create or edit a hall: name, short code, building (pick or create), seats, size (automatic
 * or fixed), features, notes, in use. Depends on: features/master/api, components/common.
 */
import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ChipToggleGroup } from '@/components/common/ChipToggleGroup'
import { Combobox } from '@/components/common/Combobox'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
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
  type Hall,
  useBuildings,
  useDeleteHall,
  useLookupList,
  useSaveBuilding,
  useSaveHall,
} from '@/features/master/api'
import { ApiError } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

const AUTO = '__auto'

export function HallForm({
  hall,
  onSaved,
  onDeleted,
}: {
  hall: Hall | null
  onSaved: (h: Hall) => void
  onDeleted?: () => void
}) {
  const buildings = useBuildings()
  const sizes = useLookupList('size_class')
  const features = useLookupList('hall_feature')
  const save = useSaveHall()
  const saveBuilding = useSaveBuilding()
  const del = useDeleteHall()
  const [name, setName] = useState(hall?.name ?? '')
  const [code, setCode] = useState(hall?.code ?? '')
  const [buildingId, setBuildingId] = useState<string | null>(
    hall?.building_id ? String(hall.building_id) : null,
  )
  const [capacity, setCapacity] = useState(hall ? String(hall.capacity) : '')
  const [size, setSize] = useState(hall?.size_class ?? AUTO)
  const [feats, setFeats] = useState<string[]>(hall?.features ?? [])
  const [notes, setNotes] = useState(hall?.notes ?? '')
  const [active, setActive] = useState(hall?.is_active ?? true)
  const [keepFree, setKeepFree] = useState(hall?.keep_free ?? false)
  const [reserved, setReserved] = useState(hall?.reserved_for_tutorials ?? false)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [confirmDelete, setConfirmDelete] = useState(false)

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const local: Record<string, string> = {}
    if (!name.trim()) local.name = copy.common.required
    const cap = Number(capacity)
    if (!/^\d+$/.test(capacity.trim()) || cap < 1) local.capacity = copy.hallsQuick.fixRows
    setErrors(local)
    if (Object.keys(local).length) return
    const body: Record<string, unknown> = {
      name: name.trim(),
      code: code.trim(),
      building_id: buildingId ? Number(buildingId) : null,
      capacity: cap,
      size_class: size === AUTO ? null : size,
      features: feats,
      notes,
      is_active: active,
      keep_free: keepFree,
      reserved_for_tutorials: reserved,
    }
    if (hall) body.rev = hall.rev
    save.mutate(
      { id: hall?.id, body },
      {
        onSuccess: (h) => {
          toast.success(hall ? copy.common.saved : copy.list.created)
          onSaved(h as Hall)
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
        <div className="grid gap-4 sm:grid-cols-[1fr_140px]">
          <Field label={copy.halls.name} error={errors.name}>
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={120}
              autoFocus={!hall}
            />
          </Field>
          <Field label={copy.halls.code} optional>
            <Input value={code} onChange={(e) => setCode(e.target.value)} maxLength={32} />
          </Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-[1fr_140px]">
          <Field label={copy.halls.building} optional>
            <Combobox
              options={(buildings.data ?? []).map((b) => ({ value: String(b.id), label: b.name }))}
              value={buildingId}
              onChange={setBuildingId}
              allowClear
              clearLabel={copy.halls.noBuilding}
              placeholder={copy.halls.noBuilding}
              onCreate={(text) =>
                saveBuilding.mutate(
                  { body: { name: text } },
                  {
                    onSuccess: (b) => setBuildingId(String(b.id)),
                    onError: (er) => toast.error(errorMessage(er)),
                  },
                )
              }
            />
          </Field>
          <Field label={copy.halls.capacity} error={errors.capacity}>
            <Input
              inputMode="numeric"
              value={capacity}
              onChange={(e) => setCapacity(e.target.value)}
              className="tabular"
            />
          </Field>
        </div>
        <Field label={copy.halls.sizeClass}>
          <Select value={size} onValueChange={setSize}>
            <SelectTrigger className="w-64">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={AUTO}>{copy.halls.sizeAuto}</SelectItem>
              {(sizes.data ?? []).map((s) => (
                <SelectItem key={s.key} value={s.key ?? ''}>
                  {s.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-fg">{copy.halls.features}</span>
          <ChipToggleGroup
            ariaLabel={copy.halls.features}
            options={(features.data ?? []).map((f) => ({ value: f.key ?? '', label: f.label }))}
            value={feats}
            onChange={setFeats}
          />
        </div>
        <Field label={copy.halls.notes} optional>
          <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} />
        </Field>
        <div className="flex items-start gap-3">
          <Switch id="hall-keep-free" checked={keepFree} onCheckedChange={setKeepFree} />
          <div>
            <Label htmlFor="hall-keep-free">{copy.halls.keepFree}</Label>
            <p className="text-[13px] text-fg-subtle">{copy.halls.keepFreeHelp}</p>
          </div>
        </div>
        <div className="flex items-start gap-3">
          <Switch id="hall-reserved" checked={reserved} onCheckedChange={setReserved} />
          <div>
            <Label htmlFor="hall-reserved">{copy.halls.reservedForTutorials}</Label>
            <p className="text-[13px] text-fg-subtle">{copy.halls.reservedForTutorialsHelp}</p>
          </div>
        </div>
        <div className="flex items-start gap-3">
          <Switch id="hall-active" checked={active} onCheckedChange={setActive} />
          <div>
            <Label htmlFor="hall-active">{copy.halls.active}</Label>
            <p className="text-[13px] text-fg-subtle">{copy.halls.activeHelp}</p>
          </div>
        </div>
      </fieldset>
      <div className="flex items-center gap-2 border-t border-border pt-4">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? copy.common.saving : hall ? copy.common.save : copy.halls.add}
        </Button>
        <div className="flex-1" />
        {hall && (
          <Button type="button" variant="destructive" onClick={() => setConfirmDelete(true)}>
            <Trash2 />
            {copy.common.delete}
          </Button>
        )}
      </div>
      {hall && (
        <ConfirmDialog
          open={confirmDelete}
          onOpenChange={setConfirmDelete}
          title={copy.list.deleteTitle(hall.name)}
          body={copy.list.deleteBody}
          actionLabel={copy.common.delete}
          destructive
          busy={del.isPending}
          onConfirm={() =>
            del.mutate(hall.id, {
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
