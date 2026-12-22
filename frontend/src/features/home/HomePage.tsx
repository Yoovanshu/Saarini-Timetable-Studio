/**
 * Home: greeting and the setup checklist in natural order (spec 11.4). Counts fill in as each
 * phase adds its data; Readiness, versions and utilisation arrive with later phases.
 */
import { CircleCheck, Circle, Wand2 } from 'lucide-react'
import { Link } from 'react-router'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { TipCard } from '@/components/common/TipCard'
import { PageHeader } from '@/components/common/PageHeader'
import { Panel } from '@/components/common/Panel'
import { Button } from '@/components/ui/button'
import { useGenerateStore } from '@/features/generate/api'
import { useDemoActions, useDemoStatus, usePrecheck } from '@/features/offerings/api'
import { errorMessage } from '@/lib/errors'
import { toast } from 'sonner'
import { useState } from 'react'
import { ReadinessPanel } from './ReadinessPanel'
import { ReviewPanel } from './ReviewPanel'
import { copy } from '@/lib/copy'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

type Item = {
  key: keyof typeof copy.home.items
  to: string
  done: boolean
  detail?: string
  optional?: boolean
}

export function HomePage() {
  const { term } = useCurrentTerm()
  const pre = usePrecheck(term?.id)
  const demo = useDemoStatus()
  const demoActions = useDemoActions()
  const [confirm, setConfirm] = useState(false)
  const openGenerate = useGenerateStore((g) => g.openWith)
  const c = pre.data?.counts ?? {}
  const n = (k: string) => c[k] ?? 0
  const items: Item[] = [
    { key: 'timeGrid', to: '/settings/time-grid', done: !!term, detail: term?.name },
    {
      key: 'halls',
      to: '/halls',
      done: n('halls') > 0,
      detail: copy.home.count(n('halls'), ...copy.home.nouns.halls),
    },
    {
      key: 'courses',
      to: '/courses',
      done: n('courses') > 0,
      detail: copy.home.count(n('courses'), ...copy.home.nouns.courses),
    },
    {
      key: 'classes',
      to: '/classes',
      done: n('classes') > 0,
      detail: copy.home.count(n('classes'), ...copy.home.nouns.classes),
    },
    {
      key: 'offerings',
      to: '/offerings',
      done: n('offerings') > 0,
      detail: copy.home.count(n('offerings'), ...copy.home.nouns.offerings),
    },
    {
      key: 'teachers',
      to: '/teachers',
      done: n('teachers') > 0,
      optional: true,
      detail:
        n('teachers') > 0
          ? copy.home.count(n('teachers'), ...copy.home.nouns.teachers)
          : copy.home.teachersCanWait,
    },
    { key: 'preferences', to: '/teachers', done: false, optional: true },
    { key: 'rules', to: '/rules', done: false, optional: true },
  ]
  return (
    <div className="max-w-3xl">
      <PageHeader
        title={copy.home.greeting}
        description={term?.name}
        actions={
          <Button size="lg" disabled={n('sessions') === 0} onClick={() => openGenerate()}>
            <Wand2 />
            {copy.home.generate}
          </Button>
        }
      />
      <div className="mb-4">
        <TipCard id="home">{copy.home.tip}</TipCard>
      </div>
      {demo.data?.has_demo && (
        <div
          role="status"
          className="mb-4 flex max-w-3xl flex-wrap items-center gap-3 rounded-lg bg-primary-tint px-4 py-3 text-primary-text"
        >
          <span className="flex-1">{copy.demo.banner}</span>
          {term && (
            <Button variant="outline" size="sm" onClick={() => setConfirm(true)}>
              {copy.demo.remove}
            </Button>
          )}
        </div>
      )}
      <Panel
        title={copy.home.checklistTitle}
        description={copy.home.checklistIntro}
        className="max-w-3xl"
      >
        <ol className="flex flex-col">
          {items.map((it, i) => (
            <li key={it.key} className="border-b border-border last:border-b-0">
              <Link
                to={it.to}
                className="flex items-center gap-4 rounded-md px-2 py-3 transition-colors hover:bg-surface-2"
              >
                <span className="w-5 text-right text-fg-subtle tabular">{i + 1}</span>
                {it.done ? (
                  <CircleCheck className="size-5 text-success" aria-label="Done" />
                ) : (
                  <Circle className="size-5 text-n-400" aria-label="Not done yet" />
                )}
                <span className={cn('flex-1', it.done ? 'text-fg' : 'text-fg-muted')}>
                  {copy.home.items[it.key]}
                  {it.optional && (
                    <span className="text-fg-subtle"> ({copy.common.optional.toLowerCase()})</span>
                  )}
                </span>
                {it.detail && <span className="text-fg-muted">{it.detail}</span>}
              </Link>
            </li>
          ))}
        </ol>
      </Panel>
      <div className="mt-4 flex flex-col gap-4">
        <ReviewPanel termId={term?.id} />
        <ReadinessPanel termId={term?.id} />
      </div>
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={copy.demo.removeTitle}
        body={copy.demo.removeBody}
        actionLabel={copy.demo.remove}
        destructive
        busy={demoActions.remove.isPending}
        onConfirm={() =>
          term &&
          demoActions.remove.mutate(term.id, {
            onSuccess: (r) => {
              setConfirm(false)
              toast.success(copy.demo.removed(r.removed))
            },
            onError: (e) => toast.error(errorMessage(e)),
          })
        }
      />
    </div>
  )
}
