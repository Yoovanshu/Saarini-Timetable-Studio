/**
 * Courses (spec 11.4): catalogue table with an odd/even semester toggle, type and "parts" chips
 * with counts, a programme filter, bulk edit (type, switch off/on), bulk delete, merge duplicates,
 * and a drawer to edit one course.
 * Depends on: features/master/api, features/courses/filters, components/common.
 */
import type { RowSelectionState } from '@tanstack/react-table'
import { BookOpen, ChevronDown, ChevronRight, Combine, Plus, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

import { DataTable, type TableColumn } from '@/components/common/DataTable'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { MergeDialog } from '@/components/common/Duplicates'
import { EmptyState } from '@/components/common/EmptyState'
import { EntityDrawer } from '@/components/common/EntityDrawer'
import { ListToolbar } from '@/components/common/ListToolbar'
import { PageHeader } from '@/components/common/PageHeader'
import { ErrorState, Loading } from '@/components/common/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { BulkButtons } from '@/features/imports/BulkButtons'
import {
  type Course,
  useBulkCourses,
  useBulkDeleteCourses,
  useCourses,
  useLookupList,
  useProgrammes,
} from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'
import { useCurrentTerm } from '@/lib/term-store'

import { CourseForm } from './CourseForm'
import { FilterChips } from './FilterChips'
import {
  ALL as FILTER_ALL,
  filterCourses,
  PARTS_ORDER,
  type Parity,
  type Parts,
  resolveView,
  typeChipLabel,
} from './filters'
import {
  groupCourses,
  orderProgrammes,
  programmeKey,
  pruneSelection,
  semesterCourseCount,
  semesterKey,
  semesterRoman,
  visibleCourseIds,
  yearOfSemester,
} from './grouping'

const ALL = '__all'

const dash = (n: number | null | undefined) => (n ? String(n) : '—')

/** Only the ticks of the given courses, so a table never counts another table's rows. */
function pickSelection(selection: RowSelectionState, courses: Course[]): RowSelectionState {
  const out: RowSelectionState = {}
  for (const c of courses) if (selection[String(c.id)]) out[String(c.id)] = true
  return out
}

/** One table's new ticks merged into the shared selection: its own ids are replaced, others stay. */
function mergeSelection(
  prev: RowSelectionState,
  courses: Course[],
  own: RowSelectionState,
): RowSelectionState {
  const next = { ...prev }
  for (const c of courses) delete next[String(c.id)]
  for (const c of courses) if (own[String(c.id)]) next[String(c.id)] = true
  return next
}

/** A collapsible group header: a heading with a chevron button, the name and the course count. */
function GroupHeader({
  level,
  name,
  count,
  open,
  controls,
  onToggle,
}: {
  level: 2 | 3
  name: string
  count: number
  open: boolean
  controls: string
  onToggle: () => void
}) {
  const Chevron = open ? ChevronDown : ChevronRight
  const Heading = level === 2 ? 'h2' : 'h3'
  return (
    <Heading className="m-0">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={controls}
        onClick={onToggle}
        className={cn(
          'flex w-full items-center gap-2 rounded-lg text-left hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-focus',
          level === 2
            ? 'px-2 py-2 text-lg font-semibold text-ink'
            : 'px-2 py-1 text-base font-medium text-fg',
        )}
      >
        <Chevron className="size-4 shrink-0 text-fg-muted" aria-hidden />
        <span>{name}</span>
        <span className="text-sm font-normal text-fg-muted">
          {copy.courses.groups.count(count)}
        </span>
      </button>
    </Heading>
  )
}

export function CoursesPage() {
  const courses = useCourses()
  const types = useLookupList('course_type')
  const programmes = useProgrammes()
  const { term } = useCurrentTerm()
  const bulk = useBulkCourses()
  const bulkDelete = useBulkDeleteCourses()
  const [query, setQueryRaw] = useState('')
  const [showInactive, setShowInactiveRaw] = useState(false)
  const [typeChoice, setTypeChoiceRaw] = useState<string>(FILTER_ALL)
  const [parts, setPartsRaw] = useState<Parts>('any')
  const [progFilter, setProgFilterRaw] = useState(ALL)
  // Until the user picks, the page follows the current term: odd or even semesters, else all.
  const [parityChoice, setParityChoiceRaw] = useState<Parity | null>(null)
  const parity: Parity =
    parityChoice ?? (term?.parity === 'odd' || term?.parity === 'even' ? term.parity : 'all')
  const [open, setOpen] = useState<number | 'new' | null>(null)
  const [selection, setSelection] = useState<RowSelectionState>({})
  // Changing any filter clears the selection, so a bulk action never reaches rows that are hidden.
  const clearing =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v)
      setSelection({})
    }
  const setQuery = clearing(setQueryRaw)
  const setShowInactive = clearing(setShowInactiveRaw)
  const setTypeChoice = clearing(setTypeChoiceRaw)
  const setParts = clearing(setPartsRaw)
  const setProgFilter = clearing(setProgFilterRaw)
  const setParityChoice = clearing(setParityChoiceRaw)
  const [merging, setMerging] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)

  const typeLabel = useMemo(
    () => Object.fromEntries((types.data ?? []).map((t) => [t.key, t.label])),
    [types.data],
  )
  const progName = useMemo(
    () => Object.fromEntries((programmes.data ?? []).map((p) => [p.id, p.name])),
    [programmes.data],
  )
  const orderedProgrammes = useMemo(() => orderProgrammes(programmes.data ?? []), [programmes.data])
  // Collapsed headers (by key). Kept in the page only; everything starts open.
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set())
  const all = courses.data ?? []
  const programmeId = progFilter === ALL ? null : Number(progFilter)
  const {
    view,
    counts,
    chips: chipTypes,
  } = useMemo(
    () => resolveView(all, { parity, programmeId, query, showInactive, type: typeChoice, parts }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [courses.data, parity, programmeId, query, showInactive, typeChoice, parts],
  )
  // A type chip that no longer has courses disappears; the list then shows every type again.
  const type = view.type
  useEffect(() => {
    if (typeChoice !== type) setTypeChoiceRaw(type)
  }, [typeChoice, type])

  const rows = useMemo(
    () => filterCourses(all, view),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [courses.data, view],
  )
  const groups = useMemo(
    () => groupCourses(rows, orderedProgrammes, parity, programmeId),
    [rows, orderedProgrammes, parity, programmeId],
  )

  // Collapsing a group drops the ticks of courses no longer visible in any expanded group.
  const toggleCollapsed = (key: string) => {
    const next = new Set(collapsed)
    const collapsing = !next.delete(key)
    if (collapsing) {
      next.add(key)
      const visible = visibleCourseIds(groups, next)
      setSelection((sel) => pruneSelection(sel, visible))
    }
    setCollapsed(next)
  }

  const columns = useMemo<TableColumn<Course>[]>(
    () => [
      {
        id: 'code',
        header: copy.courses.code,
        accessorFn: (c) => c.code ?? '',
        cell: ({ row }) => (
          <span className="font-medium text-ink tabular">{row.original.code || '—'}</span>
        ),
      },
      {
        id: 'name',
        header: copy.courses.name,
        accessorFn: (c) => c.name,
        cell: ({ row }) => (
          <span>
            {row.original.name}
            {row.original.short_name && (
              <span className="ml-2 text-xs text-fg-subtle">{row.original.short_name}</span>
            )}
          </span>
        ),
      },
      { id: 'type', header: copy.courses.type, accessorFn: (c) => typeLabel[c.type] ?? c.type },
      {
        id: 'credits',
        header: copy.courses.credits,
        accessorFn: (c) => c.credits ?? 0,
        cell: ({ row }) => <span className="tabular">{dash(row.original.credits)}</span>,
      },
      {
        id: 'lecture',
        header: copy.courses.lecture,
        accessorFn: (c) => c.default_lecture_periods ?? 0,
        cell: ({ row }) => (
          <span className="tabular">{dash(row.original.default_lecture_periods)}</span>
        ),
      },
      {
        id: 'tutorial',
        header: copy.courses.tutorial,
        accessorFn: (c) => c.default_tutorial_periods ?? 0,
        cell: ({ row }) => (
          <span className="tabular">{dash(row.original.default_tutorial_periods)}</span>
        ),
      },
      {
        id: 'practical',
        header: copy.courses.practical,
        accessorFn: (c) => c.default_practical_periods ?? 0,
        cell: ({ row }) => (
          <span className="tabular">{dash(row.original.default_practical_periods)}</span>
        ),
      },
      {
        id: 'status',
        header: copy.common.status,
        accessorFn: (c) => (c.is_active ? 1 : 0),
        cell: ({ row }) =>
          row.original.is_active ? null : <Badge variant="neutral">{copy.list.inactive}</Badge>,
      },
    ],
    [typeLabel],
  )

  // Only rows that are on screen can be acted on.
  const visibleIds = visibleCourseIds(groups, collapsed)
  const selectedIds = rows
    .filter((c) => selection[String(c.id)] && visibleIds.has(c.id))
    .map((c) => c.id)
  const current =
    typeof open === 'number' ? ((courses.data ?? []).find((c) => c.id === open) ?? null) : null
  const runBulk = (patch: { type?: string; is_active?: boolean }) =>
    bulk.mutate(
      { ids: selectedIds, patch },
      {
        onSuccess: (r) => {
          toast.success(copy.courses.bulkDone(r.length))
          setSelection({})
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    )

  return (
    <div>
      <PageHeader
        title={copy.courses.title}
        description={copy.courses.intro}
        actions={
          <>
            <BulkButtons entity="courses" />
            <Button onClick={() => setOpen('new')}>
              <Plus />
              {copy.courses.add}
            </Button>
          </>
        }
      />
      <ToggleGroup
        type="single"
        variant="outline"
        spacing={0}
        value={parity}
        onValueChange={(v) => v && setParityChoice(v as Parity)}
        aria-label={copy.courses.parity.label}
        className="mb-4"
      >
        {(['odd', 'even', 'all'] as const).map((p) => (
          <ToggleGroupItem
            key={p}
            value={p}
            className="data-[state=on]:bg-selected data-[state=on]:text-selected-fg"
          >
            {copy.courses.parity[p]}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <ListToolbar
        query={query}
        onQuery={setQuery}
        showInactive={showInactive}
        onShowInactive={setShowInactive}
      >
        <Select value={progFilter} onValueChange={setProgFilter}>
          <SelectTrigger className="w-44" aria-label={copy.courses.programme}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>{copy.courses.allProgrammes}</SelectItem>
            {(programmes.data ?? []).map((p) => (
              <SelectItem key={p.id} value={String(p.id)}>
                {p.code}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </ListToolbar>
      {all.length > 0 && (
        <div className="mb-4 flex flex-col gap-2">
          <FilterChips
            label={copy.courses.typeChips.label}
            value={type}
            onChange={setTypeChoice}
            options={[
              { value: FILTER_ALL, label: copy.courses.typeChips.all, count: counts.allTypes },
              ...chipTypes.map((k) => ({
                value: k,
                label: typeChipLabel(k, typeLabel, copy.courses.typeChips.none),
                count: counts.types[k] ?? 0,
              })),
            ]}
          />
          <FilterChips
            label={copy.courses.partsChips.label}
            value={parts}
            onChange={(v) => setParts(v as Parts)}
            options={PARTS_ORDER.map((p) => ({
              value: p,
              label: copy.courses.partsChips[p],
              count: counts.parts[p],
            }))}
          />
        </div>
      )}
      {selectedIds.length > 0 && (
        <div
          className="mb-3 flex flex-wrap items-center gap-2 rounded-lg bg-selected px-4 py-2 text-selected-fg"
          role="toolbar"
        >
          <span className="font-medium">{copy.list.selected(selectedIds.length)}</span>
          <Select value="" onValueChange={(v) => runBulk({ type: v })}>
            <SelectTrigger size="sm" className="w-40 bg-surface" aria-label={copy.courses.bulkType}>
              <SelectValue placeholder={copy.courses.bulkType} />
            </SelectTrigger>
            <SelectContent>
              {(types.data ?? []).map((t) => (
                <SelectItem key={t.key} value={t.key ?? ''}>
                  {t.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button size="sm" variant="outline" onClick={() => runBulk({ is_active: false })}>
            {copy.courses.bulkOff}
          </Button>
          <Button size="sm" variant="outline" onClick={() => runBulk({ is_active: true })}>
            {copy.courses.bulkOn}
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={selectedIds.length < 2}
            onClick={() => setMerging(true)}
          >
            <Combine />
            {copy.courses.mergeSelected}
          </Button>
          <Button size="sm" variant="destructive" onClick={() => setConfirmDelete(true)}>
            <Trash2 />
            {copy.courses.deleteSelected}
          </Button>
          <Button size="sm" variant="subtle" onClick={() => setSelection({})}>
            {copy.list.clearSelection}
          </Button>
        </div>
      )}
      {courses.isLoading ? (
        <Loading />
      ) : courses.error ? (
        <ErrorState error={courses.error} onRetry={() => void courses.refetch()} />
      ) : (courses.data ?? []).length === 0 ? (
        <div className="rounded-xl bg-surface">
          <EmptyState
            icon={BookOpen}
            title={copy.courses.emptyTitle}
            body={copy.courses.emptyBody}
            action={<Button onClick={() => setOpen('new')}>{copy.courses.add}</Button>}
          />
        </div>
      ) : rows.length === 0 || groups.length === 0 ? (
        <p className="text-fg-muted">{copy.list.noMatches}</p>
      ) : (
        <div className="flex flex-col gap-6">
          {groups.map((g) => {
            const semKey = semesterKey(g.semester)
            const semName =
              g.semester === null
                ? copy.courses.groups.anySemester
                : `${copy.courses.groups.semester(semesterRoman(g.semester))} · ${copy.courses.groups.year(yearOfSemester(g.semester))}`
            const semOpen = !collapsed.has(semKey)
            return (
              <section key={semKey} className="flex flex-col gap-3">
                <GroupHeader
                  level={2}
                  name={semName}
                  count={semesterCourseCount(g)}
                  open={semOpen}
                  controls={`courses-${semKey}`}
                  onToggle={() => toggleCollapsed(semKey)}
                />
                <div id={`courses-${semKey}`} className="flex flex-col gap-4 sm:pl-6">
                  {semOpen &&
                    g.programmes.map((pg) => {
                      const key = programmeKey(g.semester, pg.programmeId)
                      const name =
                        pg.programmeId === null
                          ? copy.courses.groups.noProgramme
                          : (progName[pg.programmeId] ??
                            copy.courses.groups.unknownProgramme(pg.programmeId))
                      const progOpen = !collapsed.has(key)
                      return (
                        <div key={key} className="flex flex-col gap-2">
                          <GroupHeader
                            level={3}
                            name={name}
                            count={pg.courses.length}
                            open={progOpen}
                            controls={`courses-${key}`}
                            onToggle={() => toggleCollapsed(key)}
                          />
                          <div id={`courses-${key}`}>
                            {progOpen && (
                              <DataTable
                                data={pg.courses}
                                columns={columns}
                                onRowClick={(c) => setOpen(c.id)}
                                selection={pickSelection(selection, pg.courses)}
                                onSelectionChange={(s) =>
                                  setSelection((prev) => mergeSelection(prev, pg.courses, s))
                                }
                                rowLabel={(c) => c.name}
                                dimRow={(c) => !c.is_active}
                                ariaLabel={copy.courses.groups.tableLabel(`${semName}, ${name}`)}
                                selectAllLabel={copy.courses.groups.selectAllIn(name)}
                              />
                            )}
                          </div>
                        </div>
                      )
                    })}
                </div>
              </section>
            )
          })}
        </div>
      )}
      <EntityDrawer
        open={open !== null}
        onOpenChange={(o) => !o && setOpen(null)}
        title={current ? current.name : copy.courses.add}
        description={current?.code ?? undefined}
      >
        {open === 'new' ? (
          <CourseForm course={null} onSaved={(c) => setOpen(c.id)} onOpenOther={setOpen} />
        ) : current ? (
          <CourseForm
            key={`${current.id}-${current.rev}`}
            course={current}
            onSaved={() => undefined}
            onDeleted={() => setOpen(null)}
            onOpenOther={setOpen}
          />
        ) : null}
      </EntityDrawer>
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={copy.courses.bulkDeleteTitle(selectedIds.length)}
        body={copy.courses.bulkDeleteBody}
        actionLabel={copy.common.delete}
        destructive
        busy={bulkDelete.isPending}
        onConfirm={() =>
          bulkDelete.mutate(selectedIds, {
            onSuccess: (r) => {
              if (r.deleted > 0) toast.success(copy.courses.bulkDeleted(r.deleted))
              if (r.in_use.length > 0)
                toast.warning(`${copy.courses.bulkKept(r.in_use.length)} ${r.in_use.join(', ')}`)
              setSelection({})
              setConfirmDelete(false)
            },
            onError: (e) => toast.error(errorMessage(e)),
          })
        }
      />
      <MergeDialog
        entity="courses"
        open={merging}
        onOpenChange={setMerging}
        onDone={() => setSelection({})}
        records={(courses.data ?? [])
          .filter((c) => selectedIds.includes(c.id))
          .map((c) => ({ id: c.id, label: c.name, hint: c.code ?? undefined }))}
      />
    </div>
  )
}
