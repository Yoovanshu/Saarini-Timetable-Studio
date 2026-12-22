/**
 * Workspace top bar (spec 11.4): version picker and menu, view switcher, what the view shows
 * (day, hall, class and students, teacher), programme filter, search, colour, card size,
 * undo and redo, and the Generate / Export / Publish actions.
 * Depends on: features/timetable/{api,context,store,layout}, master/api.
 */
import {
  CalendarDays,
  Download,
  LayoutGrid,
  MoreHorizontal,
  Palette,
  Printer,
  Redo2,
  Search,
  Send,
  Undo2,
  Wand2,
} from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Combobox } from '@/components/common/Combobox'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useProgrammes } from '@/features/master/api'
import { api, unwrap } from '@/lib/api'
import { useQuery } from '@tanstack/react-query'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

import { useGenerateStore } from '@/features/generate/api'

import { useLenses, useVersionActions } from './api'
import { CAT_BAR, catIndex } from './cat'
import { CompareDialog } from './CompareDialog'
import { ExportDialog } from './ExportDialog'
import { useTT } from './context'
import { DAY_SHORT } from './layout'
import { type View, useWorkspace } from './store'

const VIEWS: View[] = ['day', 'hall', 'class', 'teacher', 'overview']

function Segmented<T extends string | number>({
  value,
  options,
  onChange,
  label,
}: {
  value: T
  options: { value: T; label: string }[]
  onChange: (v: T) => void
  label: string
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-full bg-surface-3 p-0.5">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
          className={cn(
            'h-8 rounded-full px-3 text-[13px] font-medium text-fg-muted transition-colors',
            o.value === value ? 'bg-surface text-ink shadow-1' : 'hover:text-fg',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Toolbar() {
  const openGenerate = useGenerateStore((g) => g.openWith)
  const tt = useTT()
  const ws = useWorkspace()
  const actions = useVersionActions(tt.term?.id)
  const v = tt.version
  const programmes = useProgrammes()
  const lenses = useLenses(ws.view === 'class' ? ws.cohortId : null)
  const [renaming, setRenaming] = useState(false)
  const [name, setName] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [comparing, setComparing] = useState(false)
  const check = useQuery({
    queryKey: ['export-check', v?.id, tt.placementList.length],
    queryFn: () =>
      unwrap(
        api.GET('/api/versions/{version_id}/export-check', {
          params: { path: { version_id: v?.id as number } },
        }),
      ),
    enabled: publishing && !!v,
  })
  const canPublish = v?.status === 'draft'
  const usedProgrammes = new Set((tt.board?.cohorts ?? []).map((c) => c.programme_id))
  const teacherIds = new Set([...tt.sessions.values()].flatMap((s) => s.teacher_ids))

  const newDraft = () =>
    actions.create.mutate(copy.timetable.draftName(tt.versions.length + 1), {
      onSuccess: (nv) => tt.term && ws.setVersion(tt.term.id, nv.id),
      onError: (e) => toast.error(errorMessage(e)),
    })

  return (
    <div data-no-print className="flex flex-col gap-2 border-b border-border bg-surface px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <Select
          value={v ? String(v.id) : undefined}
          onValueChange={(id) => tt.term && ws.setVersion(tt.term.id, Number(id))}
        >
          <SelectTrigger className="w-52" aria-label={copy.timetable.version}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {tt.versions.map((x) => (
              <SelectItem key={x.id} value={String(x.id)}>
                {x.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {v && (
          <Badge variant={v.status === 'published' ? 'success' : 'neutral'}>
            {copy.timetable.statuses[v.status] ?? v.status}
          </Badge>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="subtle" size="icon-sm" aria-label={`${copy.timetable.version}: more`}>
              <MoreHorizontal />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            <DropdownMenuItem onSelect={newDraft}>{copy.timetable.newVersion}</DropdownMenuItem>
            {v && (
              <>
                <DropdownMenuItem onSelect={() => setComparing(true)}>
                  {copy.versions.compare}
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={() =>
                    actions.duplicate.mutate(v.id, {
                      onSuccess: (nv) => tt.term && ws.setVersion(tt.term.id, nv.id),
                      onError: (e) => toast.error(errorMessage(e)),
                    })
                  }
                >
                  {v.status === 'draft' ? copy.timetable.duplicate : copy.versions.restore}
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={() => {
                    setName(v.name)
                    setRenaming(true)
                  }}
                >
                  {copy.timetable.rename}
                </DropdownMenuItem>
                {v.status !== 'published' && (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem
                      className="text-clash-text"
                      onSelect={() => setDeleting(true)}
                    >
                      {copy.timetable.deleteVersion}
                    </DropdownMenuItem>
                  </>
                )}
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
        <span className="mx-1 h-6 w-px bg-border" aria-hidden />
        <Segmented
          label={copy.timetable.views.day}
          value={ws.view}
          options={VIEWS.map((x) => ({ value: x, label: copy.timetable.views[x] }))}
          onChange={(view) => ws.set({ view })}
        />
        <div className="ml-auto flex items-center gap-1">
          <Button
            variant="subtle"
            size="icon-sm"
            aria-label={copy.timetable.undo}
            title={ws.undo.at(-1)?.label}
            disabled={!ws.undo.length || !tt.canEdit}
            onClick={tt.undo}
          >
            <Undo2 />
          </Button>
          <Button
            variant="subtle"
            size="icon-sm"
            aria-label={copy.timetable.redo}
            disabled={!ws.redo.length || !tt.canEdit}
            onClick={tt.redo}
          >
            <Redo2 />
          </Button>
          <Button
            variant="subtle"
            size="icon-sm"
            aria-label={copy.timetable.printView}
            title={copy.timetable.printView}
            onClick={() => window.print()}
          >
            <Printer />
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!tt.version}
            onClick={() => setExporting(true)}
          >
            <Download />
            {copy.timetable.export}
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!canPublish}
            onClick={() => setPublishing(true)}
          >
            <Send />
            {copy.timetable.publish}
          </Button>
          <Button size="sm" onClick={() => openGenerate()}>
            <Wand2 />
            {copy.timetable.generate}
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {ws.view === 'day' && (
          <Segmented
            label={copy.timetable.day}
            value={ws.day}
            options={tt.days.map((d) => ({ value: d, label: DAY_SHORT[d] }))}
            onChange={(day) => ws.set({ day })}
          />
        )}
        {ws.view === 'hall' && (
          <div className="w-56">
            <Combobox
              ariaLabel={copy.timetable.pickHall}
              placeholder={copy.timetable.pickHall}
              options={tt.activeHalls.map((h) => ({
                value: String(h.id),
                label: h.name,
                hint: copy.timetable.seats(h.capacity),
              }))}
              value={ws.hallId ? String(ws.hallId) : null}
              onChange={(x) => ws.set({ hallId: x ? Number(x) : null })}
            />
          </div>
        )}
        {ws.view === 'class' && (
          <>
            <div className="w-56">
              <Combobox
                ariaLabel={copy.timetable.pickClass}
                placeholder={copy.timetable.pickClass}
                options={(tt.board?.cohorts ?? []).map((c) => ({
                  value: String(c.id),
                  label: c.name,
                }))}
                value={ws.cohortId ? String(ws.cohortId) : null}
                onChange={(x) => ws.set({ cohortId: x ? Number(x) : null, lens: 'all' })}
              />
            </div>
            {(lenses.data ?? []).length > 1 && (
              <Select value={ws.lens} onValueChange={(lens) => ws.set({ lens })}>
                <SelectTrigger className="w-56" aria-label={copy.timetable.lens}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {(lenses.data ?? []).map((l) => (
                    <SelectItem key={l.key} value={l.key}>
                      {l.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </>
        )}
        {ws.view === 'teacher' && (
          <div className="w-64">
            <Combobox
              ariaLabel={copy.timetable.pickTeacher}
              placeholder={copy.timetable.pickTeacher}
              options={tt.teachers
                .filter((t) => teacherIds.has(t.id))
                .map((t) => ({ value: String(t.id), label: t.display_name || t.full_name }))}
              value={ws.teacherId ? String(ws.teacherId) : null}
              onChange={(x) => ws.set({ teacherId: x ? Number(x) : null })}
            />
          </div>
        )}
        {ws.view === 'overview' && (
          <span className="flex items-center gap-1.5 text-[13px] text-fg-muted">
            <LayoutGrid className="size-4" aria-hidden />
            {copy.timetable.views.overview}
          </span>
        )}
        <span className="mx-1 h-6 w-px bg-border" aria-hidden />
        <div
          role="group"
          aria-label={copy.timetable.allProgrammes}
          className="flex flex-wrap gap-1"
        >
          {(programmes.data ?? [])
            .filter((p) => usedProgrammes.has(p.id))
            .map((p) => {
              const on = ws.programmes.includes(p.id)
              return (
                <button
                  key={p.id}
                  type="button"
                  aria-pressed={on}
                  onClick={() =>
                    ws.set({
                      programmes: on
                        ? ws.programmes.filter((x) => x !== p.id)
                        : [...ws.programmes, p.id],
                    })
                  }
                  className={cn(
                    'flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-xs font-medium',
                    on
                      ? 'border-transparent bg-selected text-selected-fg'
                      : 'border-border-strong text-fg-muted hover:bg-surface-2',
                  )}
                >
                  <span
                    className={cn('size-2 rounded-full', CAT_BAR[catIndex(p.colour)])}
                    aria-hidden
                  />
                  {p.code}
                </button>
              )
            })}
        </div>
        <div className="relative ml-auto">
          <Search
            className="pointer-events-none absolute top-2 left-2.5 size-4 text-fg-subtle"
            aria-hidden
          />
          <Input
            value={ws.search}
            onChange={(e) => ws.set({ search: e.target.value })}
            placeholder={copy.timetable.search}
            aria-label={copy.timetable.search}
            className="h-8 w-52 pl-8"
          />
        </div>
        <Select
          value={ws.colourBy}
          onValueChange={(colourBy) => ws.set({ colourBy: colourBy as typeof ws.colourBy })}
        >
          <SelectTrigger size="sm" className="w-38" aria-label={copy.timetable.colourBy}>
            <Palette className="size-4" aria-hidden />
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {Object.entries(copy.timetable.colourModes).map(([k, l]) => (
              <SelectItem key={k} value={k}>
                {l}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={ws.zoom} onValueChange={(zoom) => ws.set({ zoom: zoom as typeof ws.zoom })}>
          <SelectTrigger size="sm" className="w-32" aria-label={copy.timetable.zoom}>
            <CalendarDays className="size-4" aria-hidden />
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {Object.entries(copy.timetable.zoomModes).map(([k, l]) => (
              <SelectItem key={k} value={k}>
                {l}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <ExportDialog open={exporting} onOpenChange={setExporting} />
      <CompareDialog
        key={comparing ? 'open' : 'closed'}
        open={comparing}
        onOpenChange={setComparing}
        versions={tt.versions}
        current={v}
      />
      {v && (
        <ConfirmDialog
          open={publishing}
          onOpenChange={setPublishing}
          title={copy.versions.publishTitle(v.name)}
          body={
            <>
              {copy.versions.publishBody}
              {check.data && check.data.clashes > 0 && (
                <span className="mt-2 block font-medium text-clash-text">
                  {copy.versions.publishHasClashes(check.data.clashes)}
                </span>
              )}
            </>
          }
          actionLabel={copy.versions.publish}
          busy={actions.publish.isPending}
          onConfirm={() =>
            actions.publish.mutate(v.id, {
              onSuccess: (r) => {
                setPublishing(false)
                if (tt.term) ws.setVersion(tt.term.id, r.version.id)
                toast.success(copy.versions.published(r.version.name))
                if (r.archived) toast.info(copy.versions.replaced(r.archived))
              },
              onError: (e) => toast.error(errorMessage(e)),
            })
          }
        />
      )}
      <Dialog open={renaming} onOpenChange={setRenaming}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{copy.timetable.renameTitle}</DialogTitle>
          </DialogHeader>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="version-name">{copy.timetable.versionName}</Label>
            <Input
              id="version-name"
              value={name}
              maxLength={120}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button variant="subtle" onClick={() => setRenaming(false)}>
              {copy.common.cancel}
            </Button>
            <Button
              disabled={!name.trim() || actions.rename.isPending}
              onClick={() =>
                v &&
                actions.rename.mutate(
                  { id: v.id, rev: v.rev, name: name.trim() },
                  {
                    onSuccess: () => setRenaming(false),
                    onError: (e) => toast.error(errorMessage(e)),
                  },
                )
              }
            >
              {copy.common.save}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      {v && (
        <ConfirmDialog
          open={deleting}
          onOpenChange={setDeleting}
          title={copy.list.deleteTitle(v.name)}
          body={copy.timetable.deleteVersionBody}
          actionLabel={copy.common.delete}
          destructive
          busy={actions.remove.isPending}
          onConfirm={() =>
            actions.remove.mutate(v.id, {
              onSuccess: () => setDeleting(false),
              onError: (e) => toast.error(errorMessage(e)),
            })
          }
        />
      )}
    </div>
  )
}
