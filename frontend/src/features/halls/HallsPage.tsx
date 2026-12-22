/**
 * Halls (spec 11.4): cards grouped by building with seats, size badge and features. A card
 * opens a drawer with details, availability and (later) the hall's timetable.
 * Depends on: features/master/api, components/common, features/imports/ImportWizard.
 */
import { Building2, Plus } from 'lucide-react'
import { useMemo, useState } from 'react'

import { AvailabilityPainter } from '@/components/common/AvailabilityPainter'
import { EmptyState } from '@/components/common/EmptyState'
import { EntityDrawer } from '@/components/common/EntityDrawer'
import { ListToolbar } from '@/components/common/ListToolbar'
import { PageHeader } from '@/components/common/PageHeader'
import { SizeBadge } from '@/components/common/SizeBadge'
import { ErrorState, Loading } from '@/components/common/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { BulkButtons } from '@/features/imports/BulkButtons'
import { type Hall, useBuildings, useHalls, useLookupList } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

import { BuildingsDialog } from './BuildingsDialog'
import { FreeHallFinder } from './FreeHallFinder'
import { HallForm } from './HallForm'

export function HallsPage() {
  const halls = useHalls()
  const buildings = useBuildings()
  const sizes = useLookupList('size_class')
  const features = useLookupList('hall_feature')
  const [query, setQuery] = useState('')
  const [showInactive, setShowInactive] = useState(false)
  const [open, setOpen] = useState<Hall | 'new' | null>(null)
  const [buildingsOpen, setBuildingsOpen] = useState(false)

  const sizeLabel = useMemo(
    () => Object.fromEntries((sizes.data ?? []).map((s) => [s.key, s.label])),
    [sizes.data],
  )
  const featLabel = useMemo(
    () => Object.fromEntries((features.data ?? []).map((f) => [f.key, f.label])),
    [features.data],
  )
  const groups = useMemo(() => {
    const q = query.trim().toLowerCase()
    const list = (halls.data ?? []).filter(
      (h) =>
        (showInactive || h.is_active) && (!q || `${h.name} ${h.code}`.toLowerCase().includes(q)),
    )
    const byB = new Map<number | null, Hall[]>()
    for (const h of list)
      byB.set(h.building_id ?? null, [...(byB.get(h.building_id ?? null) ?? []), h])
    const order = [
      ...(buildings.data ?? []).map((b) => ({ id: b.id as number | null, name: b.name })),
      { id: null, name: copy.halls.noBuilding },
    ]
    return order.filter((b) => byB.has(b.id)).map((b) => ({ ...b, halls: byB.get(b.id)! }))
  }, [halls.data, buildings.data, query, showInactive])

  const current =
    open && open !== 'new' ? ((halls.data ?? []).find((h) => h.id === open.id) ?? open) : null

  return (
    <div>
      <PageHeader
        title={copy.halls.title}
        description={copy.halls.intro}
        actions={
          <>
            <FreeHallFinder />
            <Button variant="outline" onClick={() => setBuildingsOpen(true)}>
              <Building2 />
              {copy.halls.buildings}
            </Button>
            <>
              <BulkButtons entity="halls" />
              <Button onClick={() => setOpen('new')}>
                <Plus />
                {copy.halls.add}
              </Button>
            </>
          </>
        }
      />
      <ListToolbar
        query={query}
        onQuery={setQuery}
        showInactive={showInactive}
        onShowInactive={setShowInactive}
      />
      {halls.isLoading ? (
        <Loading />
      ) : halls.error ? (
        <ErrorState error={halls.error} onRetry={() => void halls.refetch()} />
      ) : (halls.data ?? []).length === 0 ? (
        <div className="rounded-xl bg-surface">
          <EmptyState
            icon={Building2}
            title={copy.halls.emptyTitle}
            body={copy.halls.emptyBody}
            action={<Button onClick={() => setOpen('new')}>{copy.halls.add}</Button>}
          />
        </div>
      ) : groups.length === 0 ? (
        <p className="text-fg-muted">{copy.list.noMatches}</p>
      ) : (
        <div className="flex flex-col gap-8">
          {groups.map((g) => (
            <section key={g.id ?? 'none'} aria-labelledby={`b-${g.id ?? 'none'}`}>
              <h2
                id={`b-${g.id ?? 'none'}`}
                className="mb-3 flex items-center gap-2 text-base font-medium text-fg-muted"
              >
                <Building2 className="size-4" aria-hidden />
                {g.name}
                <span className="font-normal text-fg-subtle">
                  {copy.list.count(g.halls.length, 'hall', 'halls')}
                </span>
              </h2>
              <ul className="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-3">
                {g.halls.map((h) => (
                  <li key={h.id}>
                    <button
                      type="button"
                      onClick={() => setOpen(h)}
                      className={cn(
                        'flex h-full w-full flex-col gap-2 rounded-lg bg-surface p-4 text-left transition-shadow hover:shadow-2 focus-visible:outline-2 focus-visible:outline-focus',
                        !h.is_active && 'opacity-70',
                      )}
                    >
                      <span className="flex items-baseline justify-between gap-2">
                        <span className="font-medium text-ink">{h.name}</span>
                        {h.code && <span className="text-xs text-fg-subtle">{h.code}</span>}
                      </span>
                      <span className="flex flex-wrap items-center gap-2 text-fg-muted">
                        <span className="tabular">{copy.halls.seats(h.capacity)}</span>
                        <SizeBadge
                          rank={h.size_rank ?? 0}
                          label={sizeLabel[h.size_class_effective ?? ''] ?? ''}
                        />
                      </span>
                      {(h.features ?? []).length > 0 && (
                        <span className="text-[13px] text-fg-subtle">
                          {(h.features ?? []).map((f) => featLabel[f] ?? f).join(', ')}
                        </span>
                      )}
                      {h.reserved_for_tutorials && (
                        <Badge variant="secondary">{copy.halls.reservedBadge}</Badge>
                      )}
                      {!h.is_active && <Badge variant="neutral">{copy.list.inactive}</Badge>}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}

      <EntityDrawer
        open={open !== null}
        onOpenChange={(o) => !o && setOpen(null)}
        title={current ? current.name : copy.halls.add}
        description={current ? copy.halls.seats(current.capacity) : undefined}
        wide={!!current}
      >
        {open === 'new' ? (
          <HallForm hall={null} onSaved={(h) => setOpen(h)} />
        ) : current ? (
          <Tabs defaultValue="details">
            <TabsList>
              <TabsTrigger value="details">{copy.halls.details}</TabsTrigger>
              <TabsTrigger value="availability">{copy.painter.title}</TabsTrigger>
              <TabsTrigger value="timetable">{copy.halls.timetable}</TabsTrigger>
            </TabsList>
            <TabsContent value="details" className="pt-4">
              <HallForm
                key={`${current.id}-${current.rev}`}
                hall={current}
                onSaved={() => undefined}
                onDeleted={() => setOpen(null)}
              />
            </TabsContent>
            <TabsContent value="availability" className="pt-4">
              <p className="mb-4 text-fg-muted">{copy.painter.intro}</p>
              <AvailabilityPainter ownerType="hall" ownerId={current.id} />
            </TabsContent>
            <TabsContent value="timetable" className="pt-4">
              <p className="text-fg-muted">{copy.halls.timetableSoon}</p>
            </TabsContent>
          </Tabs>
        ) : null}
      </EntityDrawer>
      <BuildingsDialog open={buildingsOpen} onOpenChange={setBuildingsOpen} />
    </div>
  )
}
