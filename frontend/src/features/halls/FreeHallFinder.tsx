/**
 * Find a free hall (spec 11.4): pick a day and periods, optionally seats and equipment, and
 * see which halls have nothing booked then in the chosen timetable.
 * Depends on: features/reports/api (fetchFreeHalls), features/timetable/api, master/api.
 */
import { DoorOpen } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ChipToggleGroup } from '@/components/common/ChipToggleGroup'
import { Field } from '@/components/common/Field'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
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
import { type FreeHall, fetchFreeHalls } from '@/features/reports/api'
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { useVersions } from '@/features/timetable/api'
import { useLookupList } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'

export function FreeHallFinder() {
  const [open, setOpen] = useState(false)
  const { term } = useCurrentTerm()
  const versions = useVersions(open ? term?.id : undefined)
  const tmpl = useTimeTemplate(open ? term?.id : undefined)
  const features = useLookupList('hall_feature')
  const list = versions.data ?? []
  const version =
    list.find((v) => v.status === 'published') ?? list.find((v) => v.status === 'draft') ?? list[0]
  const periods = (tmpl.data?.periods ?? []) as { index: number; label: string; start: string }[]
  const days = term?.teaching_days ?? [0, 1, 2, 3, 4]
  const [day, setDay] = useState('0')
  const [from, setFrom] = useState('1')
  const [to, setTo] = useState('1')
  const [seats, setSeats] = useState('')
  const [need, setNeed] = useState<string[]>([])
  const [result, setResult] = useState<FreeHall[] | null>(null)
  const [busy, setBusy] = useState(false)

  const search = async () => {
    if (!version) return
    const a = Math.min(Number(from), Number(to))
    const b = Math.max(Number(from), Number(to))
    setBusy(true)
    try {
      setResult(
        await fetchFreeHalls(
          version.id,
          Number(day),
          periods.map((p) => p.index).filter((p) => p >= a && p <= b),
          Number(seats) || 0,
          need,
        ),
      )
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const periodSelect = (id: string, value: string, set: (v: string) => void, label: string) => (
    <Field label={label}>
      <Select value={value} onValueChange={set}>
        <SelectTrigger id={id} className="w-32">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {periods.map((p) => (
            <SelectItem key={p.index} value={String(p.index)}>
              {p.label} ({p.start})
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  )

  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <DoorOpen />
        {copy.freeHalls.open}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{copy.freeHalls.title}</DialogTitle>
            <DialogDescription>{copy.freeHalls.intro}</DialogDescription>
          </DialogHeader>
          {!versions.isLoading && !version ? (
            <p className="text-fg-muted">{copy.freeHalls.needTimetable}</p>
          ) : (
            <>
              <div className="flex flex-wrap gap-3">
                <Field label={copy.freeHalls.day}>
                  <Select value={day} onValueChange={setDay}>
                    <SelectTrigger className="w-36">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {days.map((d) => (
                        <SelectItem key={d} value={String(d)}>
                          {copy.terms.days[d]}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </Field>
                {periodSelect('ff-from', from, setFrom, copy.freeHalls.from)}
                {periodSelect('ff-to', to, setTo, copy.freeHalls.to)}
                <Field label={copy.freeHalls.minSeats}>
                  <Input
                    inputMode="numeric"
                    className="w-28 tabular"
                    value={seats}
                    onChange={(e) => setSeats(e.target.value.replace(/\D/g, ''))}
                  />
                </Field>
              </div>
              <div className="flex flex-col gap-1.5">
                <span className="text-[13px] font-medium">{copy.freeHalls.features}</span>
                <ChipToggleGroup
                  ariaLabel={copy.freeHalls.features}
                  options={(features.data ?? []).map((f) => ({ value: f.key, label: f.label }))}
                  value={need}
                  onChange={setNeed}
                />
              </div>
              <div className="flex items-center gap-3">
                <Button disabled={busy || !version} onClick={() => void search()}>
                  {copy.freeHalls.search}
                </Button>
                {version && (
                  <span className="text-xs text-fg-muted">
                    {copy.freeHalls.basedOn(version.name)}
                  </span>
                )}
              </div>
              {result && (
                <div role="status" className="flex flex-col gap-2">
                  <p className="font-medium text-ink">
                    {result.length ? copy.freeHalls.found(result.length) : copy.freeHalls.none}
                  </p>
                  <ul className="flex flex-wrap gap-2">
                    {result.map((h) => (
                      <li
                        key={h.hall_id}
                        className="rounded-lg bg-surface-2 px-3 py-1.5 text-[13px]"
                      >
                        <span className="font-medium">{h.name}</span>
                        <span className="ml-2 text-fg-muted tabular">
                          {copy.timetable.seats(h.seats)}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
