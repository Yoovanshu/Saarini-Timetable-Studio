/**
 * "Check what was copied" (spec 14): classes, courses and rules a cloned term carried over,
 * flagged until you confirm them one by one or all at once.
 * Depends on: lib/api, TanStack Query, lib/term-store.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { Panel } from '@/components/common/Panel'
import { Button } from '@/components/ui/button'
import { api, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

export function ReviewPanel({ termId }: { termId: number | undefined }) {
  const qc = useQueryClient()
  const items = useQuery({
    queryKey: ['review', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/review', { params: { path: { term_id: termId as number } } }),
      ),
    enabled: !!termId,
  })
  const confirm = useMutation({
    mutationFn: (list: { kind: string; id: number }[] | null) =>
      unwrap(
        api.POST('/api/terms/{term_id}/review/confirm', {
          params: { path: { term_id: termId as number } },
          body: { items: list },
        }),
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['review'] })
      for (const k of ['cohorts', 'offerings', 'rules'])
        void qc.invalidateQueries({ queryKey: [k] })
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const list = items.data ?? []
  if (!list.length) return null
  return (
    <Panel
      title={copy.review.title}
      description={copy.review.intro}
      className="max-w-3xl"
      actions={
        <Button
          variant="outline"
          size="sm"
          disabled={confirm.isPending}
          onClick={() => confirm.mutate(null)}
        >
          {copy.review.confirmAll}
        </Button>
      }
    >
      <ul className="flex max-h-72 flex-col overflow-y-auto">
        {list.map((i) => (
          <li
            key={`${i.kind}-${i.id}`}
            className="flex items-center gap-3 border-b border-border py-2 last:border-b-0"
          >
            <span className="w-28 text-xs text-fg-muted">{copy.review.kinds[i.kind]}</span>
            <span className="flex-1 truncate">{i.label}</span>
            <Button asChild variant="ghost" size="xs">
              <Link to={i.link}>{copy.review.open}</Link>
            </Button>
            <Button
              variant="subtle"
              size="xs"
              disabled={confirm.isPending}
              onClick={() => confirm.mutate([{ kind: i.kind, id: i.id }])}
            >
              {copy.review.confirm}
            </Button>
          </li>
        ))}
      </ul>
    </Panel>
  )
}
