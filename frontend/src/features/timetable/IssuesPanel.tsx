/**
 * Clashes & warnings panel (spec 11.4): grouped by severity, then by kind. Each item has a
 * sentence, Show (jump to it and flash) and, for warnings and notes, Accept with a note.
 * Depends on: features/timetable/{api,context,store}.
 */
import { Check, ChevronDown, CircleAlert, Info, Search, TriangleAlert, Wand2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useGenerateStore } from '@/features/generate/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

import { type Issue, useAcknowledge } from './api'
import { useTT } from './context'
import { FitGroups } from './FitGroups'
import { SplitUnplaced } from './SplitUnplaced'
import { useShow } from './useShow'

const GROUPS = [
  { key: 'clash', title: copy.timetable.clashes, icon: CircleAlert, tone: 'text-clash-text' },
  {
    key: 'warning',
    title: copy.timetable.warnings,
    icon: TriangleAlert,
    tone: 'text-warning-text',
  },
  { key: 'info', title: copy.timetable.notes, icon: Info, tone: 'text-fg-muted' },
  { key: 'accepted', title: copy.timetable.accepted, icon: Check, tone: 'text-success-text' },
] as const

function Group({
  title,
  icon: Icon,
  tone,
  items,
  defaultOpen,
  onAccept,
  onUndo,
}: {
  title: string
  icon: typeof CircleAlert
  tone: string
  items: Issue[]
  defaultOpen: boolean
  onAccept: (i: Issue) => void
  onUndo: (i: Issue) => void
}) {
  const [open, setOpen] = useState(defaultOpen)
  const tt = useTT()
  const show = useShow()
  const openGenerate = useGenerateStore((g) => g.openWith)
  const byType = new Map<string, Issue[]>()
  for (const i of items) byType.set(i.type, [...(byType.get(i.type) ?? []), i])
  return (
    <section className="border-b border-border">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-3 py-2.5 text-left hover:bg-surface-2"
      >
        <Icon className={cn('size-4', tone)} aria-hidden />
        <span className="text-sm font-medium text-ink">{title}</span>
        <span className="rounded-full bg-surface-3 px-2 text-xs font-medium tabular">
          {items.length}
        </span>
        <ChevronDown
          className={cn('ml-auto size-4 text-fg-subtle transition-transform', open && 'rotate-180')}
          aria-hidden
        />
      </button>
      {open && (
        <div className="pb-2">
          {[...byType].map(([type, list]) => (
            <div key={type} className="px-3 pt-1">
              <h4 className="pb-1 text-xs font-medium text-fg-muted">
                {copy.timetable.issueTypes[type] ?? type} ({list.length})
              </h4>
              <ul className="flex flex-col gap-1">
                {list.slice(0, 60).map((i) => (
                  <li
                    key={i.key}
                    className="rounded-md bg-surface-2 px-2.5 py-2 text-[13px] text-fg"
                  >
                    <p>{i.message}</p>
                    {i.note && <p className="mt-0.5 text-xs text-fg-muted">“{i.note}”</p>}
                    <div className="mt-1.5 flex gap-1">
                      {i.session_ids.length > 0 && (
                        <Button variant="ghost" size="xs" onClick={() => show(i.session_ids)}>
                          <Search />
                          {copy.timetable.show}
                        </Button>
                      )}
                      {tt.canEdit && i.severity === 'clash' && (
                        <Button
                          variant="ghost"
                          size="xs"
                          onClick={() =>
                            openGenerate({
                              mode: i.type === 'unplaced' ? 'place_selected' : 'repair',
                              sessionIds: i.session_ids,
                              target: 'current',
                            })
                          }
                        >
                          <Wand2 />
                          {copy.generate.fix}
                        </Button>
                      )}
                      {tt.canEdit && i.severity !== 'clash' && !i.acknowledged && (
                        <Button variant="ghost" size="xs" onClick={() => onAccept(i)}>
                          <Check />
                          {copy.timetable.accept}
                        </Button>
                      )}
                      {tt.canEdit && i.acknowledged && (
                        <Button variant="ghost" size="xs" onClick={() => onUndo(i)}>
                          {copy.timetable.undoAccept}
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
                {list.length > 60 && (
                  <li className="px-1 text-xs text-fg-subtle">+{list.length - 60}</li>
                )}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

export function IssuesPanel() {
  const tt = useTT()
  const ack = useAcknowledge(tt.version?.id)
  const [accepting, setAccepting] = useState<Issue | null>(null)
  const [note, setNote] = useState('')
  const issues = tt.issues?.issues ?? []
  const buckets: Record<string, Issue[]> = { clash: [], warning: [], info: [], accepted: [] }
  for (const i of issues) buckets[i.acknowledged ? 'accepted' : i.severity]?.push(i)
  if (!issues.length)
    return (
      <p className="px-4 py-8 text-center text-[13px] text-fg-muted">{copy.timetable.noIssues}</p>
    )
  return (
    <div>
      {issues.some((i) => i.type === 'unplaced') && (
        <SplitUnplaced className="border-b border-border px-3 py-2.5" />
      )}
      <FitGroups className="border-b border-border px-3 py-2.5 empty:hidden" />
      {GROUPS.map((g) =>
        buckets[g.key].length ? (
          <Group
            key={g.key}
            title={g.title}
            icon={g.icon}
            tone={g.tone}
            items={buckets[g.key]}
            defaultOpen={g.key === 'clash' || (g.key === 'warning' && !buckets.clash.length)}
            onAccept={(i) => {
              setNote('')
              setAccepting(i)
            }}
            onUndo={(i) => ack.undo.mutate(i.key, { onError: (e) => toast.error(errorMessage(e)) })}
          />
        ) : null,
      )}
      <Dialog open={!!accepting} onOpenChange={(o) => !o && setAccepting(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{copy.timetable.acceptTitle}</DialogTitle>
            <DialogDescription>{accepting?.message}</DialogDescription>
          </DialogHeader>
          <p className="text-[13px] text-fg-muted">{copy.timetable.acceptBody}</p>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="ack-note">{copy.timetable.acceptNote}</Label>
            <Input
              id="ack-note"
              value={note}
              maxLength={240}
              onChange={(e) => setNote(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button variant="subtle" onClick={() => setAccepting(null)}>
              {copy.common.cancel}
            </Button>
            <Button
              disabled={ack.accept.isPending}
              onClick={() =>
                accepting &&
                ack.accept.mutate(
                  { key: accepting.key, note },
                  {
                    onSuccess: () => setAccepting(null),
                    onError: (e) => toast.error(errorMessage(e)),
                  },
                )
              }
            >
              {copy.timetable.accept}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
