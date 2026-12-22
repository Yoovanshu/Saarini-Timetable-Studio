/**
 * Readiness panel (spec 10.3): the pre-generation checks, errors first, each with a link to the
 * page where it is fixed. Shows the first few and expands on request.
 * Depends on: features/offerings/api (usePrecheck), lib/term-store.
 */
import { CircleAlert, CircleCheck, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { Panel } from '@/components/common/Panel'
import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import { usePrecheck } from '@/features/offerings/api'
import { copy } from '@/lib/copy'

const SHOWN = 6

export function ReadinessPanel({ termId }: { termId: number | undefined }) {
  const { data, isLoading, error } = usePrecheck(termId)
  const [all, setAll] = useState(false)
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} />
  const checks = [...data.checks].sort(
    (a, b) => Number(b.severity === 'error') - Number(a.severity === 'error'),
  )
  const list = all ? checks : checks.slice(0, SHOWN)
  return (
    <Panel title={copy.readiness.title} className="max-w-3xl">
      {data.counts.sessions === 0 && checks.length === 0 ? (
        <p className="text-fg-muted">{copy.readiness.empty}</p>
      ) : (
        <>
          <p className="mb-3 flex items-center gap-2 font-medium text-ink" role="status">
            {data.ready ? (
              <>
                <CircleCheck className="size-5 text-success" aria-hidden />
                {copy.readiness.ready}
              </>
            ) : (
              <>
                <CircleAlert className="size-5 text-clash" aria-hidden />
                {data.errors > 0 ? copy.readiness.notReady(data.errors) : copy.readiness.empty}
              </>
            )}
            {data.warnings > 0 && (
              <span className="ml-2 text-[13px] font-normal text-fg-muted">
                {copy.readiness.warnings(data.warnings)}
              </span>
            )}
          </p>
          <ul className="flex flex-col">
            {list.map((c, i) => (
              <li
                key={`${c.key}-${i}`}
                className="flex items-start gap-3 border-b border-border py-2.5 last:border-b-0"
              >
                {c.severity === 'error' ? (
                  <CircleAlert className="mt-0.5 size-4 shrink-0 text-clash" aria-label="Clash" />
                ) : (
                  <TriangleAlert
                    className="mt-0.5 size-4 shrink-0 text-warning"
                    aria-label="Warning"
                  />
                )}
                <span className="flex-1 text-fg">{c.message}</span>
                {c.fix && (
                  <Button asChild variant="ghost" size="xs">
                    <Link to={c.fix}>{copy.readiness.fix}</Link>
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {checks.length > SHOWN && (
            <Button variant="ghost" size="sm" className="mt-2" onClick={() => setAll(!all)}>
              {all ? copy.readiness.showFewer : `${copy.readiness.showAll} (${checks.length})`}
            </Button>
          )}
        </>
      )}
    </Panel>
  )
}
