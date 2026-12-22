/**
 * "Split the tutorial groups so they fit": for tutorials the generator could not place, breaks
 * each group up so every piece sits where all of its students are free, and places them. Codes
 * with no free period at all are listed by name; they need one of their classes moved first.
 * Depends on: features/offerings/groups-api, features/timetable/context.
 */
import { Scissors } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { useSplitUnplaced } from '@/features/offerings/groups-api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { useTT } from './context'

export function SplitUnplaced({ className }: { className?: string }) {
  const tt = useTT()
  const split = useSplitUnplaced(tt.version?.id)
  const [stuck, setStuck] = useState<string[]>([])
  const waiting = [...tt.sessions.values()].some(
    (s) => s.kind === 'tutorial' && s.auto_group && !tt.placements.has(s.id),
  )
  if (!tt.canEdit || !tt.version || tt.version.status !== 'draft' || (!waiting && !stuck.length))
    return null
  return (
    <div className={className}>
      {waiting && (
        <Button
          variant="outline"
          size="sm"
          disabled={split.isPending}
          onClick={() =>
            split.mutate(undefined, {
              onSuccess: (r) => {
                setStuck(r.stuck_codes)
                toast.success(copy.timetable.splitDone(r.placed, r.new_groups))
              },
              onError: (e) => toast.error(errorMessage(e)),
            })
          }
        >
          <Scissors />
          {copy.timetable.splitUnplaced}
        </Button>
      )}
      {stuck.length > 0 && (
        <p role="alert" className="mt-2 text-[13px] text-clash-text">
          {copy.timetable.stuckCodes(stuck.join(', '))}
        </p>
      )}
    </div>
  )
}
