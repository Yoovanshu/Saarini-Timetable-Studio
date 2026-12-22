/** "What's new" (spec 16): shown once after an update, then remembered on the server. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { api, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'

export function WhatsNew() {
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ['whats-new'],
    queryFn: () => unwrap(api.GET('/api/system/whats-new')),
  })
  const seen = useMutation({
    mutationFn: () => unwrap(api.POST('/api/system/whats-new/seen')),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['whats-new'] }),
  })
  return (
    <Dialog open={!!data?.unseen} onOpenChange={(o) => !o && seen.mutate()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{copy.whatsNew.title(data?.version ?? '')}</DialogTitle>
        </DialogHeader>
        <ul className="flex list-disc flex-col gap-2 pl-5 text-fg">
          {(data?.notes ?? []).map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
        <DialogFooter>
          <Button onClick={() => seen.mutate()}>{copy.whatsNew.ok}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
