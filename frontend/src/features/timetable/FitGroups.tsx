/**
 * "Fit tutorial groups to this timetable": after the timetable is made, students are exchanged
 * between the automatic tutorial groups of a course so each student's tutorial sits closer to their
 * other classes (less waiting). Nothing else moves. Shown only on a draft that has automatic
 * tutorial groups and a waiting problem to fix, so MBA and other classes never see it.
 * Depends on: features/offerings/groups-api, features/timetable/context, components/common.
 */
import { Shuffle } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Button } from '@/components/ui/button'
import { useRegroup } from '@/features/offerings/groups-api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { useTT } from './context'

export function FitGroups({ className }: { className?: string }) {
  const tt = useTT()
  const regroup = useRegroup(tt.version?.id)
  const [asking, setAsking] = useState(false)
  const hasGroups = [...tt.sessions.values()].some((s) => s.kind === 'tutorial' && s.auto_group)
  const waits = (tt.issues?.issues ?? []).some((i) => i.type === 'gap' && !i.acknowledged)
  if (!tt.canEdit || !tt.version || tt.version.status !== 'draft' || !hasGroups || !waits)
    return null
  return (
    <div className={className}>
      <Button
        variant="outline"
        size="sm"
        disabled={regroup.isPending}
        onClick={() => setAsking(true)}
      >
        <Shuffle />
        {copy.timetable.fitGroups}
      </Button>
      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title={copy.timetable.fitGroupsTitle}
        body={copy.timetable.fitGroupsBody}
        actionLabel={copy.timetable.fitGroupsRun}
        busy={regroup.isPending}
        onConfirm={() =>
          regroup.mutate(undefined, {
            onSuccess: (r) => {
              setAsking(false)
              toast.success(copy.timetable.fitGroupsDone(r.groups_changed, r.students_moved))
              if (r.other_drafts) toast.message(copy.timetable.fitGroupsDrafts(r.other_drafts))
            },
            onError: (e) => {
              setAsking(false)
              toast.error(errorMessage(e))
            },
          })
        }
      />
    </div>
  )
}
