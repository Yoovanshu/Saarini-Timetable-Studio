/** Settings > Audit log: newest first, filter by action, load older pages. */
import { useInfiniteQuery } from '@tanstack/react-query'
import { ScrollText } from 'lucide-react'
import { useState } from 'react'

import { EmptyState } from '@/components/common/EmptyState'
import { Panel } from '@/components/common/Panel'
import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { api, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'
import { formatDateTime } from '@/lib/format'

const PAGE = 100
const ALL = '__all'

function describeDiff(diff: Record<string, unknown> | null | undefined): string {
  if (!diff) return ''
  return Object.keys(diff).join(', ')
}

export function AuditSettings() {
  const [action, setAction] = useState(ALL)
  const q = useInfiniteQuery({
    queryKey: ['audit', action],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET('/api/audit', {
          params: {
            query: {
              limit: PAGE,
              before_id: pageParam || undefined,
              action: action === ALL ? undefined : action,
            },
          },
        }),
      ),
    getNextPageParam: (last) => (last.length === PAGE ? last[last.length - 1].id : undefined),
  })
  const rows = q.data?.pages.flat() ?? []
  return (
    <Panel
      title={copy.audit.title}
      description={copy.audit.intro}
      actions={
        <Select value={action} onValueChange={setAction}>
          <SelectTrigger className="w-52" aria-label={copy.audit.what}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>{copy.audit.allActions}</SelectItem>
            {Object.entries(copy.audit.actions).map(([k, l]) => (
              <SelectItem key={k} value={k}>
                {l}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      }
    >
      {q.isLoading ? (
        <Loading />
      ) : q.error ? (
        <ErrorState error={q.error} onRetry={() => void q.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState icon={ScrollText} title={copy.audit.empty} />
      ) : (
        <>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border-strong text-left text-fg-muted">
                <th className="py-2 pr-3 font-medium">{copy.audit.when}</th>
                <th className="py-2 pr-3 font-medium">{copy.audit.who}</th>
                <th className="py-2 pr-3 font-medium">{copy.audit.what}</th>
                <th className="py-2 font-medium">{copy.audit.details}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((e) => (
                <tr key={e.id} className="border-b border-border align-top">
                  <td className="py-2 pr-3 whitespace-nowrap text-fg-muted tabular">
                    {formatDateTime(e.at)}
                  </td>
                  <td className="py-2 pr-3">{e.username}</td>
                  <td className="py-2 pr-3">
                    {copy.audit.actions[e.action] ?? e.action}{' '}
                    {e.entity && <span className="text-fg-muted">{e.entity}</span>}
                  </td>
                  <td className="py-2 text-fg-muted">
                    {e.summary}
                    {e.diff && (
                      <span className="block text-[13px] text-fg-subtle">
                        {describeDiff(e.diff)}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {q.hasNextPage && (
            <Button
              variant="outline"
              className="mt-4"
              disabled={q.isFetchingNextPage}
              onClick={() => void q.fetchNextPage()}
            >
              {copy.audit.loadMore}
            </Button>
          )}
        </>
      )}
    </Panel>
  )
}
