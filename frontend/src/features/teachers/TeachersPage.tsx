/**
 * Teachers (spec 11.4): table with designation, priority, weekly limit, availability thumbnail
 * and status; a drawer with Profile, Availability, Teaching and Timetable tabs; merge duplicates.
 * Depends on: features/master/api, components/common.
 */
import type { RowSelectionState } from '@tanstack/react-table'
import { Combine, Plus, UserRound } from 'lucide-react'
import { useMemo, useState } from 'react'

import { AvailabilityPainter, AvailabilityThumb } from '@/components/common/AvailabilityPainter'
import { DataTable, type TableColumn } from '@/components/common/DataTable'
import { MergeDialog } from '@/components/common/Duplicates'
import { EmptyState } from '@/components/common/EmptyState'
import { EntityDrawer } from '@/components/common/EntityDrawer'
import { ListToolbar } from '@/components/common/ListToolbar'
import { PageHeader } from '@/components/common/PageHeader'
import { ErrorState, Loading } from '@/components/common/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { BulkButtons } from '@/features/imports/BulkButtons'
import { type Teacher, useAllAvailability, useLookupList, useTeachers } from '@/features/master/api'
import { copy } from '@/lib/copy'

import { TeacherForm } from './TeacherForm'

const PRIORITY_VARIANT = {
  low: 'neutral',
  normal: 'neutral',
  high: 'default',
  highest: 'secondary',
  top: 'secondary',
} as const

export function TeachersPage() {
  const teachers = useTeachers()
  const designations = useLookupList('designation')
  const grids = useAllAvailability('teacher')
  const [query, setQuery] = useState('')
  const [showInactive, setShowInactive] = useState(false)
  const [open, setOpen] = useState<number | 'new' | null>(null)
  const [selection, setSelection] = useState<RowSelectionState>({})
  const [merging, setMerging] = useState(false)

  const desLabel = useMemo(
    () => Object.fromEntries((designations.data ?? []).map((x) => [x.key, x.label])),
    [designations.data],
  )
  const gridOf = useMemo(
    () => Object.fromEntries((grids.data ?? []).map((g) => [g.owner_id, g.grid])),
    [grids.data],
  )
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (teachers.data ?? []).filter(
      (t) =>
        (showInactive || t.is_active) &&
        (!q || `${t.display_name} ${t.short_name} ${t.email}`.toLowerCase().includes(q)),
    )
  }, [teachers.data, query, showInactive])

  const columns = useMemo<TableColumn<Teacher>[]>(
    () => [
      {
        id: 'name',
        header: copy.teachers.name,
        accessorFn: (t) => t.full_name,
        cell: ({ row }) => (
          <span>
            <span className="font-medium text-ink">{row.original.display_name}</span>
            <span className="ml-2 text-xs text-fg-subtle">{row.original.short_name}</span>
          </span>
        ),
      },
      {
        id: 'designation',
        header: copy.teachers.designation,
        accessorFn: (t) => desLabel[t.designation] ?? t.designation,
      },
      {
        id: 'priority',
        header: copy.teachers.priority,
        accessorFn: (t) => ({ low: 0, normal: 1, high: 2, highest: 3, top: 4 })[t.priority] ?? 0,
        cell: ({ row }) => (
          <Badge
            variant={
              PRIORITY_VARIANT[row.original.priority as keyof typeof PRIORITY_VARIANT] ?? 'neutral'
            }
          >
            {copy.lookups.priorities[row.original.priority]}
            {row.original.important ? ` · ${copy.teachers.importantBadge}` : ''}
          </Badge>
        ),
      },
      {
        id: 'load',
        header: copy.teachers.maxWeek,
        accessorFn: (t) => t.max_periods_week ?? -1,
        cell: ({ row }) => <span className="tabular">{row.original.max_periods_week ?? '—'}</span>,
      },
      {
        id: 'availability',
        header: copy.teachers.availabilityCol,
        enableSorting: false,
        cell: ({ row }) => <AvailabilityThumb grid={gridOf[row.original.id] ?? {}} />,
      },
      {
        id: 'status',
        header: copy.common.status,
        accessorFn: (t) => (t.is_active ? 1 : 0),
        cell: ({ row }) =>
          row.original.is_active ? null : <Badge variant="neutral">{copy.list.inactive}</Badge>,
      },
    ],
    [desLabel, gridOf],
  )

  const selectedIds = Object.keys(selection)
    .filter((k) => selection[k])
    .map(Number)
  const current =
    typeof open === 'number' ? ((teachers.data ?? []).find((t) => t.id === open) ?? null) : null

  return (
    <div>
      <PageHeader
        title={copy.teachers.title}
        description={copy.teachers.intro}
        actions={
          <>
            <BulkButtons entity="teachers" />
            <Button onClick={() => setOpen('new')}>
              <Plus />
              {copy.teachers.add}
            </Button>
          </>
        }
      />
      <ListToolbar
        query={query}
        onQuery={setQuery}
        showInactive={showInactive}
        onShowInactive={setShowInactive}
      >
        {selectedIds.length > 0 && (
          <>
            <span className="text-fg-muted">{copy.list.selected(selectedIds.length)}</span>
            <Button
              variant="tonal"
              size="sm"
              disabled={selectedIds.length < 2}
              onClick={() => setMerging(true)}
            >
              <Combine />
              {copy.duplicates.merge}
            </Button>
            <Button variant="subtle" size="sm" onClick={() => setSelection({})}>
              {copy.list.clearSelection}
            </Button>
          </>
        )}
      </ListToolbar>
      {teachers.isLoading ? (
        <Loading />
      ) : teachers.error ? (
        <ErrorState error={teachers.error} onRetry={() => void teachers.refetch()} />
      ) : (teachers.data ?? []).length === 0 ? (
        <div className="rounded-xl bg-surface">
          <EmptyState
            icon={UserRound}
            title={copy.teachers.emptyTitle}
            body={copy.teachers.emptyBody}
            action={<Button onClick={() => setOpen('new')}>{copy.teachers.add}</Button>}
          />
        </div>
      ) : rows.length === 0 ? (
        <p className="text-fg-muted">{copy.list.noMatches}</p>
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          onRowClick={(t) => setOpen(t.id)}
          selection={selection}
          onSelectionChange={setSelection}
          rowLabel={(t) => t.display_name}
          dimRow={(t) => !t.is_active}
        />
      )}

      <EntityDrawer
        open={open !== null}
        onOpenChange={(o) => !o && setOpen(null)}
        title={current ? current.display_name : copy.teachers.add}
        description={current ? desLabel[current.designation] : undefined}
        wide={!!current}
      >
        {open === 'new' ? (
          <TeacherForm teacher={null} onSaved={(t) => setOpen(t.id)} onOpenOther={setOpen} />
        ) : current ? (
          <Tabs defaultValue="profile">
            <TabsList>
              <TabsTrigger value="profile">{copy.teachers.profile}</TabsTrigger>
              <TabsTrigger value="availability">{copy.teachers.availability}</TabsTrigger>
              <TabsTrigger value="teaching">{copy.teachers.teaching}</TabsTrigger>
              <TabsTrigger value="timetable">{copy.teachers.timetable}</TabsTrigger>
            </TabsList>
            <TabsContent value="profile" className="pt-4">
              <TeacherForm
                key={`${current.id}-${current.rev}`}
                teacher={current}
                onSaved={() => undefined}
                onDeleted={() => setOpen(null)}
                onOpenOther={setOpen}
              />
            </TabsContent>
            <TabsContent value="availability" className="pt-4">
              <p className="mb-4 text-fg-muted">{copy.painter.intro}</p>
              <AvailabilityPainter
                ownerType="teacher"
                ownerId={current.id}
                copyOptions={(teachers.data ?? []).map((t) => ({
                  id: t.id,
                  label: t.display_name,
                }))}
              />
            </TabsContent>
            <TabsContent value="teaching" className="pt-4">
              <p className="text-fg-muted">{copy.teachers.teachingSoon}</p>
            </TabsContent>
            <TabsContent value="timetable" className="pt-4">
              <p className="text-fg-muted">{copy.teachers.timetableSoon}</p>
            </TabsContent>
          </Tabs>
        ) : null}
      </EntityDrawer>
      <MergeDialog
        entity="teachers"
        open={merging}
        onOpenChange={setMerging}
        onDone={() => setSelection({})}
        records={(teachers.data ?? [])
          .filter((t) => selectedIds.includes(t.id))
          .map((t) => ({
            id: t.id,
            label: t.display_name,
            hint: t.email || desLabel[t.designation],
          }))}
      />
    </div>
  )
}
