/**
 * Terms (spec 14): every term with its status, "New term" (blank, or a copy of an earlier
 * term with a choice of what to copy), and Archive / Make active again.
 * Depends on: features/settings/{useTermApi,TermForm}, lib/term-store.
 */
import { Archive, ArchiveRestore, Plus } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Panel } from '@/components/common/Panel'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { type Term, useCurrentTerm, useTermStore } from '@/lib/term-store'

import { HalfYearFields } from './HalfYearFields'
import { type HalfYearDraft, halfYearOf, parityOf } from './half-year'
import { useCloneTerm, useCreateTerm, useTermSuggestion, useTermStatus } from './useTermApi'

type Choices = { structures: boolean; offerings: boolean; rules: boolean; timetable: boolean }

function NewTermDialog({
  terms,
  open,
  onOpenChange,
}: {
  terms: Term[]
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const navigate = useNavigate()
  const suggestion = useTermSuggestion()
  const create = useCreateTerm()
  const clone = useCloneTerm()
  const s = suggestion.data
  const [edit, setEdit] = useState<Partial<HalfYearDraft>>({})
  const v: HalfYearDraft | undefined = s ? { ...s, ...edit } : undefined
  const parity = v ? parityOf(halfYearOf(v.start_month)) : undefined
  // the newest earlier term of the same semester (odd/even) is the recommended source
  const same = parity
    ? [...terms].filter((t) => t.parity === parity).sort((a, b) => b.id - a.id)[0]
    : undefined
  const newest = [...terms].sort((a, b) => b.id - a.id)[0]
  const [mode, setMode] = useState<'blank' | 'clone'>(terms.length ? 'clone' : 'blank')
  const [sourceId, setSourceId] = useState<number | null>(null)
  const [choices, setChoices] = useState<Choices>({
    structures: true,
    offerings: true,
    rules: true,
    timetable: false,
  })
  if (!v || !parity) return null
  const source = terms.find((t) => t.id === (sourceId ?? same?.id ?? newest?.id))
  const body = {
    name: v.name,
    parity,
    start_month: v.start_month,
    start_year: v.start_year,
    end_month: v.end_month,
    end_year: v.end_year,
  }
  const set = (c: Partial<Choices>) => {
    const next = { ...choices, ...c }
    if (!next.structures) {
      next.offerings = false
      next.timetable = false
    }
    if (!next.offerings) next.timetable = false
    setChoices(next)
  }
  const submit = () => {
    const fail = (e: unknown) => toast.error(errorMessage(e))
    if (mode === 'blank' || !source) {
      create.mutate(body, {
        onSuccess: () => {
          toast.success(copy.terms.created)
          onOpenChange(false)
          navigate('/')
        },
        onError: fail,
      })
      return
    }
    clone.mutate(
      { sourceId: source.id, body: { term: body, include: choices } },
      {
        onSuccess: (out) => {
          toast.success(copy.termsAdmin.created(out.cohorts, out.offerings))
          for (const n of out.notes) toast.info(n)
          onOpenChange(false)
          navigate('/')
        },
        onError: fail,
      },
    )
  }
  const busy = create.isPending || clone.isPending
  const checks: [keyof Choices, string, string][] = [
    ['structures', copy.termsAdmin.copyStructures, copy.termsAdmin.copyStructuresHelp],
    ['offerings', copy.termsAdmin.copyOfferings, copy.termsAdmin.copyOfferingsHelp],
    ['rules', copy.termsAdmin.copyRules, copy.termsAdmin.copyRulesHelp],
    ['timetable', copy.termsAdmin.copyTimetable, copy.termsAdmin.copyTimetableHelp],
  ]
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{copy.termsAdmin.newTitle}</DialogTitle>
          <DialogDescription>{copy.termsAdmin.intro}</DialogDescription>
        </DialogHeader>
        <HalfYearFields value={v} onChange={setEdit} />
        {terms.length > 0 && (
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium text-ink">
              {copy.termsAdmin.startFrom}
            </legend>
            <RadioGroup value={mode} onValueChange={(m) => setMode(m as 'blank' | 'clone')}>
              {(['clone', 'blank'] as const).map((m) => (
                <div key={m} className="flex items-center gap-2">
                  <RadioGroupItem value={m} id={`nt-mode-${m}`} />
                  <Label htmlFor={`nt-mode-${m}`} className="font-normal">
                    {copy.termsAdmin[m]}
                  </Label>
                </div>
              ))}
            </RadioGroup>
          </fieldset>
        )}
        {mode === 'clone' && terms.length > 0 && (
          <>
            <fieldset className="flex flex-col gap-2">
              <legend className="mb-1 text-sm font-medium text-ink">
                {copy.termsAdmin.copyFrom}
              </legend>
              <RadioGroup
                value={String(source?.id ?? '')}
                onValueChange={(x) => setSourceId(Number(x))}
              >
                {[...terms]
                  .sort((a, b) => b.id - a.id)
                  .map((t) => (
                    <div key={t.id} className="flex items-center gap-2">
                      <RadioGroupItem value={String(t.id)} id={`nt-src-${t.id}`} />
                      <Label htmlFor={`nt-src-${t.id}`} className="font-normal">
                        {t.name}
                        {same?.id === t.id && (
                          <span className="ml-2 text-xs text-fg-muted">
                            {copy.termsAdmin.suggested}
                          </span>
                        )}
                      </Label>
                    </div>
                  ))}
              </RadioGroup>
            </fieldset>
            <fieldset className="flex flex-col gap-2.5">
              <legend className="mb-1 text-sm font-medium text-ink">
                {copy.termsAdmin.whatToCopy}
              </legend>
              {checks.map(([key, label, help]) => {
                const blocked =
                  (key === 'offerings' && !choices.structures) ||
                  (key === 'timetable' && !choices.offerings)
                return (
                  <div key={key} className="flex items-start gap-2">
                    <Checkbox
                      id={`nt-${key}`}
                      className="mt-0.5"
                      checked={choices[key]}
                      disabled={blocked}
                      onCheckedChange={(c) => set({ [key]: c === true })}
                    />
                    <Label htmlFor={`nt-${key}`} className="flex flex-col items-start font-normal">
                      {label}
                      <span className="text-xs text-fg-muted">{help}</span>
                    </Label>
                  </div>
                )
              })}
            </fieldset>
          </>
        )}
        <DialogFooter>
          <Button variant="subtle" onClick={() => onOpenChange(false)}>
            {copy.common.cancel}
          </Button>
          <Button disabled={busy || !v.name.trim()} onClick={submit}>
            {busy ? copy.termsAdmin.creating : copy.termsAdmin.create}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function TermsPanel() {
  const { terms } = useCurrentTerm()
  const setTermId = useTermStore((s) => s.setTermId)
  const status = useTermStatus()
  const [adding, setAdding] = useState(0)
  const [archiving, setArchiving] = useState<Term | null>(null)
  const byId = new Map(terms.map((t) => [t.id, t.name]))
  const change = (t: Term, to: 'planning' | 'active' | 'archived', message: string) =>
    status.mutate(
      { id: t.id, rev: t.rev, status: to },
      {
        onSuccess: () => {
          toast.success(message)
          setArchiving(null)
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    )
  return (
    <Panel
      title={copy.termsAdmin.title}
      description={copy.termsAdmin.intro}
      actions={
        <Button onClick={() => setAdding(adding + 1)}>
          <Plus />
          {copy.termsAdmin.newTerm}
        </Button>
      }
    >
      <ul className="flex flex-col">
        {[...terms]
          .sort((a, b) => b.id - a.id)
          .map((t) => (
            <li
              key={t.id}
              className="flex flex-wrap items-center gap-3 border-b border-border py-2.5 last:border-b-0"
            >
              <button
                type="button"
                className="font-medium text-ink hover:underline"
                onClick={() => setTermId(t.id)}
              >
                {t.name}
              </button>
              <Badge
                variant={
                  t.status === 'archived'
                    ? 'neutral'
                    : t.status === 'active'
                      ? 'success'
                      : 'default'
                }
              >
                {copy.terms.statuses[t.status]}
              </Badge>
              {t.cloned_from && (
                <span className="text-xs text-fg-muted">
                  {copy.termsAdmin.fromTerm(byId.get(t.cloned_from) ?? '')}
                </span>
              )}
              <span className="flex-1" />
              {t.status !== 'archived' && (
                <>
                  {t.status === 'planning' && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => change(t, 'active', copy.termsAdmin.reopened)}
                    >
                      {copy.termsAdmin.makeActive}
                    </Button>
                  )}
                  <Button variant="subtle" size="sm" onClick={() => setArchiving(t)}>
                    <Archive />
                    {copy.termsAdmin.archive}
                  </Button>
                </>
              )}
              {t.status === 'archived' && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => change(t, 'active', copy.termsAdmin.reopened)}
                >
                  <ArchiveRestore />
                  {copy.termsAdmin.reopen}
                </Button>
              )}
            </li>
          ))}
      </ul>
      {adding > 0 && (
        <NewTermDialog key={adding} terms={terms} open onOpenChange={(o) => !o && setAdding(0)} />
      )}
      <ConfirmDialog
        open={!!archiving}
        onOpenChange={(o) => !o && setArchiving(null)}
        title={copy.termsAdmin.archiveTitle(archiving?.name ?? '')}
        body={copy.termsAdmin.archiveBody}
        actionLabel={copy.termsAdmin.archive}
        busy={status.isPending}
        onConfirm={() => archiving && change(archiving, 'archived', copy.termsAdmin.archived)}
      />
    </Panel>
  )
}
