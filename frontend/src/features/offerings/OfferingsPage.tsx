/**
 * Who teaches what (spec 11.4): classes down the left with a completeness dot, the selected
 * class's courses on the right (parts, teachers, periods, students, status). A row opens the
 * course editor in a drawer. The class is kept in the URL (?class=) so links and Back work.
 * Depends on: features/offerings/{api,OfferingEditor}, features/classes/api, master/api.
 */
import { BookOpen, ListChecks, Plus, Users } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { EmptyState } from '@/components/common/EmptyState'
import { EntityDrawer } from '@/components/common/EntityDrawer'
import { PageHeader } from '@/components/common/PageHeader'
import { ErrorState, Loading } from '@/components/common/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useClassLoad, useCohorts } from '@/features/classes/api'
import { BulkButtons } from '@/features/imports/BulkButtons'
import { LoadBar } from '@/features/classes/ClassTime'
import { useTeachers } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

import { type Offering, useOfferings } from './api'
import { OfferingEditor } from './OfferingEditor'
import { SubjectsDialog } from './SubjectsDialog'
import { TutorialGroupsDialog } from './TutorialGroupsDialog'

type Completeness = 'done' | 'partial' | 'empty'
const DOT: Record<Completeness, string> = {
  done: 'bg-success',
  partial: 'bg-warning',
  empty: 'border border-border-strong bg-surface',
}
const KIND_SHORT: Record<string, string> = {
  lecture: 'L',
  tutorial: 'T',
  practical: 'P',
  other: 'O',
}

function partsSummary(o: Offering): string {
  return o.components
    .map((c) => {
      const b = c.batches
      if (b.length === 0) return KIND_SHORT[c.kind]
      const per = b[0].periods_per_week
      const same = b.every((x) => x.periods_per_week === per)
      return b.length === 1 || !same
        ? `${KIND_SHORT[c.kind]}${b.map((x) => x.periods_per_week).join('+')}`
        : `${KIND_SHORT[c.kind]}${per}×${b.length}`
    })
    .join(' · ')
}

export function OfferingsPage() {
  const { term } = useCurrentTerm()
  const cohorts = useCohorts(term?.id)
  const offerings = useOfferings(term?.id)
  const load = useClassLoad(term?.id)
  const teachers = useTeachers()
  const [params, setParams] = useSearchParams()
  const [editing, setEditingState] = useState<Offering | 'new' | null>(null)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [groupsOpen, setGroupsOpen] = useState(false)
  const [subjectsOpen, setSubjectsOpen] = useState(false)
  // Keep the record while the drawer slides out, so its title does not flicker.
  const setEditing = (o: Offering | 'new' | null) => {
    if (o) setEditingState(o)
    setDrawerOpen(!!o)
  }

  const list = cohorts.data ?? []
  const classId = Number(params.get('class')) || list[0]?.id || null
  const current = list.find((c) => c.id === classId)
  const teacherName = useMemo(
    () => new Map((teachers.data ?? []).map((t) => [t.id, t.short_name || t.display_name])),
    [teachers.data],
  )
  const byClass = useMemo(() => {
    const m = new Map<number, Offering[]>()
    for (const o of offerings.data ?? [])
      for (const c of o.cohort_ids) m.set(c, [...(m.get(c) ?? []), o])
    return m
  }, [offerings.data])
  const completeness = (id: number): Completeness => {
    const os = byClass.get(id) ?? []
    if (!os.length) return 'empty'
    return os.every((o) => o.status === 'ok') ? 'done' : 'partial'
  }
  const rows = classId ? (byClass.get(classId) ?? []) : []
  const classLoad = load.data?.find((l) => l.cohort_id === classId)
  const editingOffering = editing === 'new' ? null : editing
  const liveEditing = editingOffering
    ? ((offerings.data ?? []).find((o) => o.id === editingOffering.id) ?? editingOffering)
    : null

  return (
    <div>
      <PageHeader
        title={copy.offerings.title}
        description={copy.offerings.intro}
        actions={
          <>
            {term && <BulkButtons entity="course_plan" termId={term.id} />}
            {term && <BulkButtons entity="teacher_allocation" termId={term.id} />}
            <Button variant="outline" onClick={() => setGroupsOpen(true)}>
              <Users />
              {copy.groupsDialog.open}
            </Button>
            {current && (
              <Button variant="outline" onClick={() => setSubjectsOpen(true)}>
                <ListChecks />
                {copy.subjects.open}
              </Button>
            )}
            {current && (
              <Button onClick={() => setEditing('new')}>
                <Plus />
                {copy.offerings.add}
              </Button>
            )}
          </>
        }
      />
      {cohorts.isLoading || offerings.isLoading ? (
        <Loading />
      ) : cohorts.error || offerings.error ? (
        <ErrorState error={cohorts.error ?? offerings.error} />
      ) : list.length === 0 ? (
        <div className="rounded-xl bg-surface">
          <EmptyState
            icon={BookOpen}
            title={copy.offerings.completeness.empty}
            body={copy.offerings.noClasses}
            action={
              <Button asChild variant="outline">
                <Link to="/classes">{copy.nav.classes}</Link>
              </Button>
            }
          />
        </div>
      ) : (
        <div className="grid gap-6 md:grid-cols-[240px_minmax(0,1fr)]">
          <nav aria-label={copy.nav.classes} className="flex flex-col gap-0.5">
            {list.map((c) => {
              const state = completeness(c.id)
              const n = (byClass.get(c.id) ?? []).length
              return (
                <button
                  key={c.id}
                  type="button"
                  aria-current={c.id === classId ? 'true' : undefined}
                  onClick={() => setParams({ class: String(c.id) })}
                  className={cn(
                    'flex items-center gap-3 rounded-full px-4 py-2 text-left transition-colors',
                    c.id === classId
                      ? 'bg-selected font-medium text-selected-fg'
                      : 'text-fg hover:bg-surface-3',
                  )}
                >
                  <span
                    className={cn('size-2.5 shrink-0 rounded-full', DOT[state])}
                    role="img"
                    aria-label={copy.offerings.completeness[state]}
                  />
                  <span className="flex-1 truncate">{c.display_name}</span>
                  <span className="text-xs text-fg-muted tabular">{n}</span>
                </button>
              )
            })}
          </nav>
          <section className="flex min-w-0 flex-col gap-4" aria-label={current?.display_name}>
            {current && (
              <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
                <h2 className="text-lg font-medium text-ink">{current.display_name}</h2>
                <span className="text-[13px] text-fg-muted tabular">
                  {copy.classes.students(current.strength)}
                </span>
                {classLoad && (
                  <LoadBar used={classLoad.max_periods} available={classLoad.available_periods} />
                )}
              </div>
            )}
            {rows.length === 0 ? (
              <div className="rounded-xl bg-surface">
                <EmptyState
                  icon={BookOpen}
                  title={copy.offerings.completeness.empty}
                  body={copy.offerings.emptyClass}
                  action={<Button onClick={() => setEditing('new')}>{copy.offerings.add}</Button>}
                />
              </div>
            ) : (
              <div className="overflow-x-auto rounded-xl bg-surface">
                <table className="w-full min-w-[640px] text-left">
                  <thead className="border-b border-border text-[13px] text-fg-muted">
                    <tr>
                      <th className="px-4 py-3 font-medium">{copy.offerings.course}</th>
                      <th className="px-4 py-3 font-medium">{copy.offerings.components}</th>
                      <th className="px-4 py-3 font-medium">{copy.offerings.teachers}</th>
                      <th className="px-4 py-3 text-right font-medium">{copy.offerings.periods}</th>
                      <th className="px-4 py-3 text-right font-medium">
                        {copy.offerings.headcount}
                      </th>
                      <th className="px-4 py-3 font-medium">{copy.offerings.status}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((o) => {
                      const ids = [
                        ...new Set(
                          o.components.flatMap((c) => c.batches.flatMap((b) => b.teacher_ids)),
                        ),
                      ]
                      return (
                        <tr
                          key={o.id}
                          className="cursor-pointer border-b border-border last:border-0 hover:bg-surface-2"
                          onClick={() => setEditing(o)}
                        >
                          <td className="px-4 py-3">
                            {o.course_code && (
                              <div className="text-xs whitespace-nowrap text-fg-muted tabular">
                                {o.course_code}
                              </div>
                            )}
                            <button
                              type="button"
                              className="text-left font-medium text-ink hover:underline"
                              onClick={(e) => {
                                e.stopPropagation()
                                setEditing(o)
                              }}
                            >
                              {o.label_override || o.course_name}
                            </button>
                            {o.audience_label !== current?.display_name && (
                              <div className="text-xs text-fg-muted">{o.audience_label}</div>
                            )}
                          </td>
                          <td className="px-4 py-3 whitespace-nowrap text-fg-muted tabular">
                            {partsSummary(o)}
                          </td>
                          <td className="px-4 py-3">
                            {ids.length === 0 ? (
                              <Badge variant="warning">{copy.offerings.tba}</Badge>
                            ) : (
                              <span className="text-fg">
                                {ids.map((i) => teacherName.get(i) ?? '?').join(', ')}
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right tabular">{o.total_periods}</td>
                          <td className="px-4 py-3 text-right tabular">{o.headcount}</td>
                          <td className="px-4 py-3">
                            <Badge variant={o.status === 'ok' ? 'success' : 'warning'}>
                              {copy.offerings.statuses[o.status]}
                            </Badge>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
      <EntityDrawer
        open={drawerOpen && !!editing && !!term && !!classId}
        onOpenChange={(o) => !o && setEditing(null)}
        title={
          liveEditing ? liveEditing.label_override || liveEditing.course_name : copy.offerings.add
        }
        description={current?.display_name}
        wide="xl"
      >
        {editing && term && classId && (
          <OfferingEditor
            key={liveEditing ? `${liveEditing.id}-${liveEditing.rev}` : 'new'}
            termId={term.id}
            cohortId={classId}
            offering={liveEditing}
            onSaved={(o) => setEditing(o)}
            onDeleted={() => setEditing(null)}
          />
        )}
      </EntityDrawer>
      {term && (
        <SubjectsDialog
          termId={term.id}
          initialClassId={classId}
          open={subjectsOpen}
          onOpenChange={setSubjectsOpen}
        />
      )}
      {term && (
        <TutorialGroupsDialog termId={term.id} open={groupsOpen} onOpenChange={setGroupsOpen} />
      )}
    </div>
  )
}
