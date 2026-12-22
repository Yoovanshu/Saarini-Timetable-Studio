/**
 * Duplicate handling (spec 11.5): a notice under a name field ("Possible duplicate"), and a
 * dialog to merge several records into one. Depends on: features/master/api (merge).
 */
import { CopyCheck } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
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
import { type Match, useMerge } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

export function DuplicateNotice({
  matches,
  person = true,
  onOpen,
}: {
  matches: Match[]
  person?: boolean
  onOpen: (id: number) => void
}) {
  if (!matches.length) return null
  const m = matches[0]
  return (
    <div
      role="status"
      className="flex flex-wrap items-center gap-3 rounded-md bg-warning-tint px-3 py-2 text-warning-text"
    >
      <CopyCheck className="size-4" aria-hidden />
      <span className="flex-1">
        <strong className="font-medium">{copy.duplicates.title}.</strong>{' '}
        {person ? copy.duplicates.body(m.label) : copy.duplicates.bodyThing(m.label)}
      </span>
      <Button type="button" size="sm" variant="outline" onClick={() => onOpen(m.id)}>
        {copy.duplicates.open}
      </Button>
    </div>
  )
}

export function MergeDialog({
  entity,
  records,
  open,
  onOpenChange,
  onDone,
}: {
  entity: 'teachers' | 'courses'
  records: { id: number; label: string; hint?: string }[]
  open: boolean
  onOpenChange: (o: boolean) => void
  onDone?: () => void
}) {
  const [keep, setKeep] = useState<string>('')
  const merge = useMerge(entity)
  const keepId = Number(keep || records[0]?.id)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{copy.duplicates.mergeTitle}</DialogTitle>
          <DialogDescription>{copy.duplicates.mergeBody}</DialogDescription>
        </DialogHeader>
        <RadioGroup value={String(keepId)} onValueChange={setKeep} className="flex flex-col gap-2">
          {records.map((r) => (
            <div
              key={r.id}
              className="flex items-center gap-3 rounded-md border border-border px-3 py-2"
            >
              <RadioGroupItem value={String(r.id)} id={`keep-${r.id}`} />
              <Label htmlFor={`keep-${r.id}`} className="flex-1 font-normal">
                {r.label}
                {r.hint && <span className="ml-2 text-fg-subtle">{r.hint}</span>}
              </Label>
              {r.id === keepId && (
                <span className="text-xs text-primary-text">{copy.duplicates.keep}</span>
              )}
            </div>
          ))}
        </RadioGroup>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            {copy.common.cancel}
          </Button>
          <Button
            disabled={records.length < 2 || merge.isPending}
            onClick={() =>
              merge.mutate(
                {
                  keep_id: keepId,
                  merge_ids: records.filter((r) => r.id !== keepId).map((r) => r.id),
                },
                {
                  onSuccess: () => {
                    toast.success(copy.duplicates.merged)
                    onOpenChange(false)
                    onDone?.()
                  },
                  onError: (e) => toast.error(errorMessage(e)),
                },
              )
            }
          >
            {copy.duplicates.mergeAction(records.length - 1)}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
