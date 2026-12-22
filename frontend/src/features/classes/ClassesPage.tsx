/**
 * Classes & students (spec 11.4): programmes with their class cards for the current term; a
 * class opens an editor with Overview, Groups, Electives, Time and Load tabs.
 * Depends on: features/classes/*, features/master/api (programmes), lib/term-store.
 */
import { GraduationCap, ListChecks, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { EntityDrawer } from '@/components/common/EntityDrawer'
import { PageHeader } from '@/components/common/PageHeader'
import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { type Programme, useProgrammes } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

import { AddClassDialog } from './AddClassDialog'
import { useCohort, useCohortMutations, useCohorts } from './api'
import { ClassElectives } from './ClassElectives'
import { ClassGroups } from './ClassGroups'
import { ClassOverview } from './ClassOverview'
import { ClassLoad, ClassTime } from './ClassTime'
import { CAT_BG, ProgrammeDialog } from './ProgrammeDialog'
import { StandardSetupDialog } from './StandardSetupDialog'

function ClassEditor({ id, onDeleted }: { id: number; onDeleted: () => void }) {
  const { data, isLoading, error } = useCohort(id)
  const m = useCohortMutations(id)
  const [confirm, setConfirm] = useState(false)
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} />
  return (
    <>
      <Tabs defaultValue="overview">
        <TabsList>
          {(['overview', 'groups', 'electives', 'time', 'load'] as const).map((t) => (
            <TabsTrigger key={t} value={t}>
              {copy.classes.tabs[t]}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="overview" className="pt-4">
          <ClassOverview key={`${data.rev}-${data.sections.length}`} cohort={data} />
          <Button variant="destructive" className="mt-8" onClick={() => setConfirm(true)}>
            <Trash2 />
            {copy.classes.deleteClass}
          </Button>
        </TabsContent>
        <TabsContent value="groups" className="pt-4">
          <ClassGroups cohort={data} />
        </TabsContent>
        <TabsContent value="electives" className="pt-4">
          <ClassElectives cohort={data} />
        </TabsContent>
        <TabsContent value="time" className="pt-4">
          <ClassTime key={data.rev} cohort={data} />
        </TabsContent>
        <TabsContent value="load" className="pt-4">
          <ClassLoad cohort={data} />
        </TabsContent>
      </Tabs>
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={copy.list.deleteTitle(data.display_name)}
        body={copy.classes.deleteClassBody}
        actionLabel={copy.classes.deleteClass}
        destructive
        busy={m.remove.isPending}
        onConfirm={() =>
          m.remove.mutate(undefined, {
            onSuccess: () => {
              setConfirm(false)
              onDeleted()
            },
            onError: (e) => toast.error(errorMessage(e)),
          })
        }
      />
    </>
  )
}

export function ClassesPage() {
  const { term } = useCurrentTerm()
  const programmes = useProgrammes()
  const cohorts = useCohorts(term?.id)
  const [params, setParams] = useSearchParams()
  const openId = Number(params.get('class')) || null
  const [adding, setAdding] = useState<number | true | null>(null)
  const [progOpen, setProgOpen] = useState<Programme | 'new' | null>(null)
  const [setupOpen, setSetupOpen] = useState(false)
  const current = (cohorts.data ?? []).find((c) => c.id === openId)
  const setOpen = (id: number | null) => setParams(id ? { class: String(id) } : {})

  return (
    <div>
      <PageHeader
        title={copy.classes.title}
        description={copy.classes.intro}
        actions={
          <>
            {term && (
              <Button
                variant={cohorts.data && cohorts.data.length === 0 ? 'default' : 'outline'}
                onClick={() => setSetupOpen(true)}
              >
                <ListChecks />
                {copy.classes.standardSetup.button}
              </Button>
            )}
            <Button variant="outline" onClick={() => setProgOpen('new')}>
              <Plus />
              {copy.programmes.add}
            </Button>
            {term && (programmes.data ?? []).length > 0 && (
              <Button onClick={() => setAdding(true)}>
                <Plus />
                {copy.classes.add}
              </Button>
            )}
          </>
        }
      />
      {programmes.isLoading || cohorts.isLoading ? (
        <Loading />
      ) : programmes.error ? (
        <ErrorState error={programmes.error} />
      ) : (programmes.data ?? []).length === 0 ? (
        <div className="rounded-xl bg-surface">
          <EmptyState
            icon={GraduationCap}
            title={copy.programmes.emptyTitle}
            body={copy.classes.noProgrammes}
            action={<Button onClick={() => setProgOpen('new')}>{copy.programmes.add}</Button>}
          />
        </div>
      ) : (
        <div className="flex flex-col gap-8">
          {(programmes.data ?? []).map((p) => {
            const list = (cohorts.data ?? []).filter((c) => c.programme_id === p.id)
            return (
              <section key={p.id} aria-labelledby={`prog-${p.id}`}>
                <div className="mb-3 flex items-center gap-3">
                  <span
                    className={cn('h-6 w-1.5 rounded-full', CAT_BG[p.colour ?? 0])}
                    aria-hidden
                  />
                  <h2 id={`prog-${p.id}`} className="text-base font-medium text-ink">
                    {p.code} <span className="font-normal text-fg-muted">{p.name}</span>
                  </h2>
                  <Button
                    variant="subtle"
                    size="icon-xs"
                    aria-label={`${copy.common.edit} ${p.code}`}
                    onClick={() => setProgOpen(p)}
                  >
                    <Pencil />
                  </Button>
                  {term && (
                    <Button variant="ghost" size="xs" onClick={() => setAdding(p.id)}>
                      <Plus />
                      {copy.classes.add}
                    </Button>
                  )}
                </div>
                {list.length === 0 ? (
                  <p className="text-[13px] text-fg-subtle">{copy.classes.emptyBody}</p>
                ) : (
                  <ul className="grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-3">
                    {list.map((c) => {
                      const secs = c.sections.filter((s) => !s.is_hidden)
                      return (
                        <li key={c.id}>
                          <button
                            type="button"
                            onClick={() => setOpen(c.id)}
                            className="flex h-full w-full flex-col gap-1.5 rounded-lg bg-surface p-4 text-left transition-shadow hover:shadow-2"
                          >
                            <span className="font-medium text-ink">{c.display_name}</span>
                            <span className="text-[13px] text-fg-muted tabular">
                              {copy.classes.students(c.strength)}
                              {secs.length > 0 &&
                                `, ${copy.classes.sectionCount(secs.length)} (${secs.map((s) => s.name).join(', ')})`}
                            </span>
                            <span className="text-[13px] text-fg-subtle tabular">
                              {[
                                c.group_set_count ? copy.classes.groupSets(c.group_set_count) : '',
                                c.combination_count ? copy.classes.combos(c.combination_count) : '',
                              ]
                                .filter(Boolean)
                                .join(', ')}
                            </span>
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </section>
            )
          })}
        </div>
      )}
      <EntityDrawer
        open={!!current}
        onOpenChange={(o) => !o && setOpen(null)}
        title={current?.display_name ?? ''}
        description={current ? copy.classes.students(current.strength) : undefined}
        wide
      >
        {current && <ClassEditor id={current.id} onDeleted={() => setOpen(null)} />}
      </EntityDrawer>
      {adding !== null && term && (
        <AddClassDialog
          termId={term.id}
          open
          onOpenChange={(o) => !o && setAdding(null)}
          onCreated={(id) => setOpen(id)}
          programmeId={adding === true ? undefined : adding}
        />
      )}
      {setupOpen && term && (
        <StandardSetupDialog
          termId={term.id}
          open
          onOpenChange={(o) => !o && setSetupOpen(false)}
        />
      )}
      {progOpen && (
        <ProgrammeDialog
          programme={progOpen === 'new' ? null : progOpen}
          open
          onOpenChange={(o) => !o && setProgOpen(null)}
        />
      )}
    </div>
  )
}
