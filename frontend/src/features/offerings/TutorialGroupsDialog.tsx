/**
 * Automatic groups at a glance (Who teaches what toolbar): for each course and class the number
 * of groups, their sizes, whether each sits in a faculty cabin or needs a hall, the teachers,
 * the student codes on demand, and anything that stops groups being made. "Build groups"
 * brings them up to date; "Rebuild from scratch" forms them again and asks first, because a
 * draft timetable may then need those sessions placed again.
 * Depends on: features/offerings/groups-api, features/master/api (teachers), components/common.
 */
import { ChevronDown } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useTeachers } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

import { type ComponentGroups, useBuildGroups, useTutorialGroups } from './groups-api'

function ComponentBlock({
  row,
  teacherName,
}: {
  row: ComponentGroups
  teacherName: (id: number) => string
}) {
  const [shown, setShown] = useState<number | null>(null)
  const t = copy.groupsDialog
  return (
    <section className="flex flex-col gap-2 rounded-lg bg-surface-2 p-4">
      <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="font-medium text-ink">
          {row.course_code ? `${row.course_code} ` : ''}
          {row.course_name}
        </h3>
        <span className="text-[13px] text-fg-muted">
          {t.kinds[row.kind] ?? row.kind} · {row.classes.join(', ')}
        </span>
        <span className="text-[13px] text-fg-subtle">{t.groups(row.groups.length)}</span>
      </header>
      {row.problems.map((p) => (
        <p key={p} role="alert" className="text-[13px] text-clash-text">
          {p}
        </p>
      ))}
      {row.waiting.length > 0 && (
        <p className="text-[13px] text-warning-text">{t.waiting(row.waiting.join(', '))}</p>
      )}
      {row.missing.length > 0 && (
        <p className="text-[13px] text-warning-text">{t.missing(row.missing.length)}</p>
      )}
      {row.doubled.length > 0 && (
        <p className="text-[13px] text-warning-text">{t.doubled(row.doubled.length)}</p>
      )}
      {row.groups.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border-strong text-left text-fg-muted">
              <th className="py-1.5 pr-3 font-medium">{t.group}</th>
              <th className="py-1.5 pr-3 text-right font-medium">{t.size}</th>
              <th className="py-1.5 pr-3 font-medium">{t.where}</th>
              <th className="py-1.5 pr-3 font-medium">{t.teachers}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {row.groups.map((g) => (
              <tr key={g.batch_id} className="border-b border-border align-top">
                <td className="py-1.5 pr-3">
                  {g.name} <Badge variant="neutral">{g.is_auto ? t.auto : t.byHand}</Badge>
                </td>
                <td className="py-1.5 pr-3 text-right tabular">{g.size}</td>
                <td className="py-1.5 pr-3">{g.cabin ? t.cabin : t.hall}</td>
                <td className="py-1.5 pr-3">
                  {g.teacher_ids.length ? g.teacher_ids.map(teacherName).join(', ') : t.tba}
                </td>
                <td className="py-1.5 text-right">
                  <Button
                    variant="ghost"
                    size="xs"
                    aria-expanded={shown === g.batch_id}
                    onClick={() => setShown(shown === g.batch_id ? null : g.batch_id)}
                  >
                    {t.codes}
                    <ChevronDown
                      className={cn('transition-transform', shown === g.batch_id && 'rotate-180')}
                      aria-hidden
                    />
                  </Button>
                  {shown === g.batch_id && (
                    <p className="mt-1 text-left text-xs text-fg-muted">{g.codes.join(', ')}</p>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

export function TutorialGroupsDialog({
  termId,
  open,
  onOpenChange,
}: {
  termId: number
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const groups = useTutorialGroups(termId, open)
  const teachers = useTeachers()
  const build = useBuildGroups(termId)
  const [confirm, setConfirm] = useState(false)
  const t = copy.groupsDialog
  const names = new Map(
    (teachers.data ?? []).map((x) => [x.id, x.short_name || x.display_name || x.full_name]),
  )
  const teacherName = (id: number) => names.get(id) ?? '?'
  const run = (rebuild: boolean) =>
    build.mutate(rebuild, {
      onSuccess: (r) => {
        setConfirm(false)
        toast.success(t.done(r.created, r.changed, r.removed))
        for (const p of r.problems) toast.error(p)
      },
      onError: (e) => toast.error(errorMessage(e)),
    })
  const rows = groups.data?.components ?? []
  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="max-h-[92vh] grid-rows-[auto_1fr_auto] sm:max-w-4xl">
          <DialogHeader>
            <DialogTitle>{t.title}</DialogTitle>
            <DialogDescription>{t.intro}</DialogDescription>
          </DialogHeader>
          <div className="flex min-h-0 flex-col gap-4 overflow-y-auto pr-1">
            {groups.isLoading ? (
              <p className="text-fg-muted">{copy.common.loading}</p>
            ) : rows.length === 0 ? (
              <p className="text-fg-muted">{t.none}</p>
            ) : (
              rows.map((r) => (
                <ComponentBlock key={r.component_id} row={r} teacherName={teacherName} />
              ))
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              {copy.common.close}
            </Button>
            <>
              <Button
                variant="outline"
                disabled={build.isPending || rows.length === 0}
                onClick={() => setConfirm(true)}
              >
                {t.rebuild}
              </Button>
              <Button disabled={build.isPending || rows.length === 0} onClick={() => run(false)}>
                {t.build}
              </Button>
            </>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={t.rebuildTitle}
        body={t.rebuildBody}
        actionLabel={t.rebuild}
        busy={build.isPending}
        onConfirm={() => run(true)}
      />
    </>
  )
}
