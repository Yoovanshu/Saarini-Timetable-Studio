/**
 * "Set up this term": shows the classes of the term's parity (odd: Sem I and III, even: Sem II
 * and IV) for every programme the course list covers, then creates the missing ones in one step.
 * It only adds; classes that already exist are left alone. The wording lives in standard-setup.
 * Depends on: features/classes/{api,standard-setup}, components/common/States, components/ui.
 */
import { Loader2 } from 'lucide-react'

import { ErrorState, Loading } from '@/components/common/States'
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
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { copy } from '@/lib/copy'

import { useStandardSetupCommit, useStandardSetupPreview } from './api'
import { paritySentence, ruleLines, studentSplit } from './standard-setup'

export function StandardSetupDialog({
  termId,
  open,
  onOpenChange,
}: {
  termId: number
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const t = copy.classes.standardSetup
  const preview = useStandardSetupPreview(termId, open)
  const commit = useStandardSetupCommit(termId)
  const data = preview.data
  const fresh = data ? data.classes.filter((c) => !c.exists).length : 0

  const submit = () => commit.mutate(undefined, { onSuccess: () => onOpenChange(false) })

  // Esc and a click outside must not close the dialog while the classes are being created.
  const guardedOpenChange = (o: boolean) => {
    if (!o && commit.isPending) return
    onOpenChange(o)
  }

  return (
    <Dialog open={open} onOpenChange={guardedOpenChange}>
      <DialogContent className="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{t.title}</DialogTitle>
          <DialogDescription>
            {data ? `${paritySentence(data.parity, data.semesters)} ${t.introMore}` : t.introMore}
          </DialogDescription>
        </DialogHeader>
        <div className="flex max-h-[60vh] flex-col gap-4 overflow-y-auto">
          {preview.isLoading ? (
            <Loading label={t.loading} />
          ) : preview.error || !data ? (
            <ErrorState error={preview.error} onRetry={() => void preview.refetch()} />
          ) : (
            <>
              {data.classes.length === 0 ? (
                <p className="text-[13px] text-fg-muted">{t.noClasses}</p>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{t.colClass}</TableHead>
                      <TableHead>{t.colStudents}</TableHead>
                      <TableHead className="text-right">{t.colCore}</TableHead>
                      <TableHead className="text-right">{t.colElectives}</TableHead>
                      <TableHead>{t.colStatus}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.classes.map((c) => (
                      <TableRow key={`${c.programme_id}-${c.semester}`}>
                        <TableCell className="font-medium text-ink">{c.label}</TableCell>
                        <TableCell className="tabular">
                          {studentSplit(c.strength, c.sections)}
                        </TableCell>
                        <TableCell className="text-right tabular">{c.core_subjects}</TableCell>
                        <TableCell className="text-right tabular">{c.elective_options}</TableCell>
                        <TableCell>
                          <Badge variant={c.exists ? 'neutral' : 'success'}>
                            {c.exists ? t.statusThere : t.statusNew}
                          </Badge>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
              {data.skipped.length > 0 && (
                <div className="text-[13px] text-fg-muted">
                  <p className="font-medium">{t.skippedTitle}</p>
                  <ul className="mt-1 list-disc pl-5">
                    {data.skipped.map((s, i) => (
                      <li key={i}>{t.skipped(s.programme_name, s.reason)}</li>
                    ))}
                  </ul>
                </div>
              )}
              {ruleLines(data.rules).length > 0 && (
                <div className="text-[13px] text-fg-muted">
                  <p className="font-medium">{t.rulesTitle}</p>
                  <ul className="mt-1 list-disc pl-5">
                    {ruleLines(data.rules).map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="flex flex-col gap-1 text-[13px] text-fg-subtle">
                <p>{t.noteEstimates}</p>
                <p>{t.noteExisting}</p>
                <p>{t.noteElectives}</p>
              </div>
              {data.classes.length > 0 && fresh === 0 && (
                <p role="status" className="text-sm text-ink">
                  {t.allDone}
                </p>
              )}
            </>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={commit.isPending}>
            {copy.common.cancel}
          </Button>
          <Button onClick={submit} disabled={!data || fresh === 0 || commit.isPending}>
            {commit.isPending && <Loader2 className="animate-spin" />}
            {commit.isPending ? t.working : t.confirm(fresh)}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
