/**
 * Export dialog (spec 13): choose views and which halls, classes or teachers, the file type
 * (Excel, PDF, both), paper, colour, text size and a few layout switches, the students' codes in
 * tutorial cells (off by default), or the "Match office format" preset. Warns when the timetable
 * is a draft or still has clashes.
 * Depends on: features/timetable/{api,context}, lib/api (downloadPost), master/api.
 */
import { useQuery } from '@tanstack/react-query'
import { CircleAlert, Download, Info } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Combobox } from '@/components/common/Combobox'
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
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { api, downloadPost, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { useTT } from './context'

const VIEWS = ['hall', 'day', 'class', 'teacher', 'list', 'workload', 'utilisation'] as const
type View = (typeof VIEWS)[number]
const PICKABLE = { hall: 'hall_ids', class: 'class_ids', teacher: 'teacher_ids' } as const

function Chosen({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: { value: string; label: string }[]
  value: number[]
  onChange: (v: number[]) => void
}) {
  const names = new Map(options.map((o) => [Number(o.value), o.label]))
  return (
    <div className="ml-7 flex flex-col gap-1.5">
      <div className="flex flex-wrap gap-1">
        {value.map((id) => (
          <button
            key={id}
            type="button"
            className="rounded-full bg-selected px-2.5 py-0.5 text-xs font-medium text-selected-fg"
            aria-label={`${copy.common.remove} ${names.get(id) ?? id}`}
            onClick={() => onChange(value.filter((x) => x !== id))}
          >
            {names.get(id) ?? id} ×
          </button>
        ))}
      </div>
      <Combobox
        ariaLabel={label}
        placeholder={label}
        options={options.filter((o) => !value.includes(Number(o.value)))}
        value={null}
        onChange={(v) => v && onChange([...value, Number(v)])}
      />
    </div>
  )
}

export function ExportDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const tt = useTT()
  const versionId = tt.version?.id
  const check = useQuery({
    queryKey: ['export-check', versionId, tt.placementList.length],
    queryFn: () =>
      unwrap(
        api.GET('/api/versions/{version_id}/export-check', {
          params: { path: { version_id: versionId as number } },
        }),
      ),
    enabled: open && !!versionId,
  })
  const [views, setViews] = useState<View[]>(['hall'])
  const [format, setFormat] = useState<'pdf' | 'xlsx' | 'both'>('pdf')
  const [paper, setPaper] = useState<'A4' | 'A3'>('A4')
  const [colour, setColour] = useState(true)
  const [fontSize, setFontSize] = useState('8')
  const [teachers, setTeachers] = useState(true)
  const [breaks, setBreaks] = useState(false)
  const [merge, setMerge] = useState(true)
  const [footer, setFooter] = useState(true)
  const [office, setOffice] = useState(false)
  const [codes, setCodes] = useState(false)
  const [only, setOnly] = useState<Record<string, number[] | null>>({
    hall: null,
    class: null,
    teacher: null,
  })
  const [busy, setBusy] = useState(false)

  const pickOptions: Record<string, { value: string; label: string }[]> = {
    hall: tt.activeHalls.map((h) => ({ value: String(h.id), label: h.name })),
    class: (tt.board?.cohorts ?? []).map((c) => ({ value: String(c.id), label: c.name })),
    teacher: tt.teachers.map((t) => ({
      value: String(t.id),
      label: t.display_name || t.full_name,
    })),
  }

  const submit = async () => {
    if (!versionId) return
    setBusy(true)
    try {
      const pdfViews = views.filter((v) => v !== 'list' || format !== 'pdf')
      const body: Record<string, unknown> = {
        version_id: versionId,
        views: pdfViews,
        format,
        paper,
        colour,
        font_size: Number(fontSize),
        include_teachers: teachers,
        merge_doubles: merge,
        show_breaks: breaks,
        footer_extras: footer,
        office_format: office,
        show_codes: codes,
      }
      for (const [view, key] of Object.entries(PICKABLE))
        if (views.includes(view as View) && only[view]) body[key] = only[view]
      const name = await downloadPost('/api/exports/timetable', body)
      toast.success(copy.exportDialog.done(name))
      onOpenChange(false)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const usable = views.filter((v) => !(v === 'list' && format === 'pdf'))
  const c = check.data

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{copy.exportDialog.title}</DialogTitle>
          <DialogDescription>{copy.exportDialog.intro}</DialogDescription>
        </DialogHeader>

        {c && (c.is_draft || c.clashes > 0 || c.unplaced > 0) && (
          <div className="flex flex-col gap-1.5" role="status">
            {c.is_draft && (
              <p className="flex items-center gap-2 text-[13px] text-fg-muted">
                <Info className="size-4 shrink-0" aria-hidden />
                {copy.exportDialog.warnDraft}
              </p>
            )}
            {c.clashes > 0 && (
              <p className="flex items-center gap-2 text-[13px] text-clash-text">
                <CircleAlert className="size-4 shrink-0" aria-hidden />
                {copy.exportDialog.warnClashes(c.clashes)}
              </p>
            )}
            {c.unplaced > 0 && (
              <p className="flex items-center gap-2 text-[13px] text-warning-text">
                <CircleAlert className="size-4 shrink-0" aria-hidden />
                {copy.exportDialog.warnUnplaced(c.unplaced)}
              </p>
            )}
          </div>
        )}

        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium text-ink">{copy.exportDialog.views}</legend>
          {VIEWS.map((v) => {
            const on = views.includes(v)
            return (
              <div key={v} className="flex flex-col gap-1.5">
                <div className="flex items-center gap-2">
                  <Checkbox
                    id={`view-${v}`}
                    checked={on}
                    onCheckedChange={(x) =>
                      setViews(x ? [...views, v] : views.filter((y) => y !== v))
                    }
                  />
                  <Label htmlFor={`view-${v}`} className="font-normal">
                    {copy.exportDialog.viewOptions[v]}
                  </Label>
                </div>
                {on && v in PICKABLE && (
                  <div className="ml-7 flex flex-wrap items-center gap-3">
                    <RadioGroup
                      className="flex gap-4"
                      value={only[v] ? 'selected' : 'all'}
                      onValueChange={(x) => setOnly({ ...only, [v]: x === 'all' ? null : [] })}
                      aria-label={`${copy.exportDialog.which}: ${copy.exportDialog.viewOptions[v]}`}
                    >
                      {(['all', 'selected'] as const).map((x) => (
                        <div key={x} className="flex items-center gap-1.5">
                          <RadioGroupItem value={x} id={`only-${v}-${x}`} />
                          <Label htmlFor={`only-${v}-${x}`} className="font-normal">
                            {copy.exportDialog[x]}
                          </Label>
                        </div>
                      ))}
                    </RadioGroup>
                  </div>
                )}
                {on && only[v] && v in PICKABLE && (
                  <Chosen
                    label={
                      v === 'hall'
                        ? copy.exportDialog.pickHalls
                        : v === 'class'
                          ? copy.exportDialog.pickClasses
                          : copy.exportDialog.pickTeachers
                    }
                    options={pickOptions[v]}
                    value={only[v]}
                    onChange={(ids) => setOnly({ ...only, [v]: ids })}
                  />
                )}
              </div>
            )
          })}
          {views.includes('list') && format === 'pdf' && (
            <p className="text-xs text-fg-muted">{copy.exportDialog.listNote}</p>
          )}
        </fieldset>

        <div className="grid gap-5 sm:grid-cols-2">
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium text-ink">
              {copy.exportDialog.format}
            </legend>
            <RadioGroup value={format} onValueChange={(v) => setFormat(v as typeof format)}>
              {(['pdf', 'xlsx', 'both'] as const).map((f) => (
                <div key={f} className="flex items-center gap-2">
                  <RadioGroupItem value={f} id={`format-${f}`} />
                  <Label htmlFor={`format-${f}`} className="font-normal">
                    {copy.exportDialog.formats[f]}
                  </Label>
                </div>
              ))}
            </RadioGroup>
          </fieldset>
          <div className="flex flex-col gap-3">
            <div className="flex items-center gap-3">
              <Label htmlFor="exp-paper" className="w-24 font-normal">
                {copy.exportDialog.paper}
              </Label>
              <Select value={paper} onValueChange={(v) => setPaper(v as 'A4' | 'A3')}>
                <SelectTrigger id="exp-paper" size="sm" className="w-28">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="A4">A4</SelectItem>
                  <SelectItem value="A3">A3</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="flex items-center gap-3">
              <Label htmlFor="exp-colour" className="w-24 font-normal">
                {copy.exportDialog.colour}
              </Label>
              <Select
                value={colour && !office ? 'colour' : 'bw'}
                disabled={office}
                onValueChange={(v) => setColour(v === 'colour')}
              >
                <SelectTrigger id="exp-colour" size="sm" className="w-44">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(copy.exportDialog.colours).map(([k, l]) => (
                    <SelectItem key={k} value={k}>
                      {l}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex items-center gap-3">
              <Label htmlFor="exp-size" className="w-24 font-normal">
                {copy.exportDialog.fontSize}
              </Label>
              <Select value={fontSize} onValueChange={setFontSize}>
                <SelectTrigger id="exp-size" size="sm" className="w-28">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(copy.exportDialog.sizes).map(([k, l]) => (
                    <SelectItem key={k} value={k}>
                      {l}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
        </div>

        <div className="flex flex-col gap-2.5">
          {(
            [
              ['teachers', copy.exportDialog.teachers, teachers, setTeachers],
              ['breaks', copy.exportDialog.breaks, breaks, setBreaks],
              ['merge', copy.exportDialog.merge, merge && !office, setMerge],
              ['footer', copy.exportDialog.footer, footer && !office, setFooter],
            ] as const
          ).map(([k, label, on, set]) => (
            <div key={k} className="flex items-center gap-2">
              <Switch
                id={`exp-${k}`}
                checked={on}
                disabled={office && k !== 'teachers' && k !== 'breaks'}
                onCheckedChange={set}
              />
              <Label htmlFor={`exp-${k}`} className="font-normal">
                {label}
              </Label>
            </div>
          ))}
          <div className="flex items-start gap-2">
            <Checkbox
              id="exp-codes"
              className="mt-0.5"
              checked={codes}
              onCheckedChange={(x) => setCodes(x === true)}
            />
            <Label htmlFor="exp-codes" className="flex flex-col items-start font-normal">
              {copy.exportDialog.codes}
              <span className="text-xs text-fg-muted">{copy.exportDialog.codesHelp}</span>
            </Label>
          </div>
          <div className="flex items-start gap-2 rounded-lg bg-surface-2 p-3">
            <Switch id="exp-office" checked={office} onCheckedChange={setOffice} />
            <Label htmlFor="exp-office" className="flex flex-col items-start font-normal">
              {copy.exportDialog.office}
              <span className="text-xs text-fg-muted">{copy.exportDialog.officeHelp}</span>
            </Label>
          </div>
        </div>

        <DialogFooter>
          <Button variant="subtle" onClick={() => onOpenChange(false)}>
            {copy.common.cancel}
          </Button>
          <Button
            disabled={busy || usable.length === 0 || !versionId}
            onClick={() => void submit()}
          >
            <Download />
            {busy ? copy.exportDialog.exporting : copy.exportDialog.export}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
