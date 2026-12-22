/**
 * Compare two timetables of the term (spec 14): what moved, was added or was removed, and a
 * revision notice (PDF or Excel) grouped by teacher and by class.
 * Depends on: features/timetable/{api,context}, lib/api (downloadPost).
 */
import { FileSpreadsheet, FileText } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { downloadPost } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { type Version, useCompare } from './api'

export function VersionPair({
  versions,
  a,
  b,
  onA,
  onB,
}: {
  versions: Version[]
  a: number | null
  b: number | null
  onA: (id: number) => void
  onB: (id: number) => void
}) {
  const pick = (label: string, value: number | null, on: (id: number) => void, id: string) => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Select value={value ? String(value) : undefined} onValueChange={(v) => on(Number(v))}>
        <SelectTrigger id={id} className="w-52">
          <SelectValue placeholder={copy.reports.pickEarlier} />
        </SelectTrigger>
        <SelectContent>
          {versions.map((v) => (
            <SelectItem key={v.id} value={String(v.id)}>
              {v.status === 'draft' ? v.name : `${v.name} (${copy.timetable.statuses[v.status]})`}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
  return (
    <div className="flex flex-wrap gap-4">
      {pick(copy.versions.earlier, a, onA, 'cmp-a')}
      {pick(copy.versions.later, b, onB, 'cmp-b')}
    </div>
  )
}

export function ChangesList({ a, b }: { a: number | null; b: number | null }) {
  const cmp = useCompare(a, b)
  const [busy, setBusy] = useState('')
  const notice = async (format: 'pdf' | 'xlsx') => {
    if (!a || !b) return
    setBusy(format)
    try {
      await downloadPost('/api/exports/revision-notice', { a, b, format })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy('')
    }
  }
  if (!a || !b || a === b) return <p className="text-fg-muted">{copy.reports.emptyChanges}</p>
  if (cmp.isLoading) return <p className="text-fg-muted">{copy.common.loading}</p>
  const d = cmp.data
  if (!d) return null
  return (
    <div className="flex flex-col gap-3">
      <p className="font-medium text-ink">{copy.versions.summary(d.moved, d.added, d.removed)}</p>
      {d.changes.length === 0 ? (
        <p className="text-fg-muted">{copy.versions.none}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={!!busy}
              onClick={() => void notice('pdf')}
            >
              <FileText />
              {copy.versions.noticePdf}
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={!!busy}
              onClick={() => void notice('xlsx')}
            >
              <FileSpreadsheet />
              {copy.versions.noticeXlsx}
            </Button>
            <span className="text-xs text-fg-muted">{copy.versions.noticeHelp}</span>
          </div>
          <div className="max-h-96 overflow-auto rounded-lg border border-border">
            <table className="w-full text-left text-[13px]">
              <thead className="sticky top-0 bg-surface-2 text-fg-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">{copy.offerings.course}</th>
                  <th className="px-3 py-2 font-medium">{copy.versions.was}</th>
                  <th className="px-3 py-2 font-medium">{copy.versions.now}</th>
                </tr>
              </thead>
              <tbody>
                {d.changes.map((c) => (
                  <tr key={c.session_id} className="border-t border-border align-top">
                    <td className="px-3 py-2">
                      <Badge
                        variant={
                          c.kind === 'moved'
                            ? 'default'
                            : c.kind === 'added'
                              ? 'success'
                              : 'warning'
                        }
                        className="mr-2"
                      >
                        {copy.versions.kinds[c.kind]}
                      </Badge>
                      {c.label}
                      <span className="block text-xs text-fg-muted">
                        {[...c.classes, ...c.teachers].join(' · ')}
                      </span>
                    </td>
                    <td className="px-3 py-2 tabular">{c.was || '–'}</td>
                    <td className="px-3 py-2 tabular">{c.now || '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}

export function CompareDialog({
  open,
  onOpenChange,
  versions,
  current,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  versions: Version[]
  current: Version | null
}) {
  const earlier =
    versions.find((v) => v.id !== current?.id && v.status !== 'draft') ??
    versions.find((v) => v.id !== current?.id)
  const [a, setA] = useState<number | null>(earlier?.id ?? null)
  const [b, setB] = useState<number | null>(current?.id ?? null)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{copy.versions.compareTitle}</DialogTitle>
          <DialogDescription>{copy.versions.compareIntro}</DialogDescription>
        </DialogHeader>
        <VersionPair versions={versions} a={a} b={b} onA={setA} onB={setB} />
        <ChangesList a={a} b={b} />
      </DialogContent>
    </Dialog>
  )
}
