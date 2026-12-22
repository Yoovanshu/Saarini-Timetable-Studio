/**
 * "Offer electives": tick the electives that run this term, type how many students take each
 * and, for classes with tracks, how many students are in each track. A live seat check shows
 * whether the numbers add up; it is advice only and never stops Save.
 * Depends on: features/classes/{api,elective-offers}, components/ui, lib/copy, lib/errors.
 */
import { Loader2 } from 'lucide-react'
import { useState } from 'react'

import { ErrorState, Loading } from '@/components/common/States'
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
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'

import { type CohortDetail, useElectiveOffers, useSaveElectiveOffers } from './api'
import {
  buildBody,
  type Candidate,
  checkSeats,
  type Draft,
  draftFrom,
  type ElectiveOffers,
  groupCandidates,
  isDirty,
  lectureGroupsView,
  periodsLabel,
  type Tone,
} from './elective-offers'

const toneClass: Record<Tone, string> = {
  ok: 'text-success-text',
  warn: 'text-warning-text',
  info: 'text-fg-muted',
}

const digits = (v: string) => v.replace(/\D/g, '')

function LectureGroups({
  c,
  name,
  state,
  d,
  update,
  disabled,
}: {
  c: Candidate
  name: string
  state: ElectiveOffers
  d: Draft['offers'][number]
  update: (patch: Partial<Draft['offers'][number]>) => void
  disabled: boolean
}) {
  const t = copy.classes.offerElectives
  const view = lectureGroupsView(state, c, d)
  if (!view) return null
  const selected = d.lectureGroups
    ? (view.choices.find((x) => x.groups.join('|') === d.lectureGroups?.join('|')) ?? null)
    : null
  const value = selected?.label ?? view.defaultKey
  return (
    <div className="mt-1 flex flex-col gap-1 pl-7">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[13px] font-medium text-ink">{t.lectureGroups}</span>
        <Select
          value={value}
          disabled={disabled}
          onValueChange={(v) => {
            const choice = view.choices.find((x) => x.label === v)
            if (choice) update({ lectureGroups: choice.groups })
          }}
        >
          <SelectTrigger size="sm" className="max-w-full" aria-label={t.lectureGroupsFor(name)}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent position="popper">
            {view.choices.map((x) => (
              <SelectItem key={x.label} value={x.label}>
                <span className={cn(!x.fits && 'text-warning-text')}>
                  {x.label} {t.aboutStudents(x.sizes)}
                  {!x.fits && view.limit != null && `, ${t.tooBig(view.limit)}`}
                </span>
                {x.suggested && <span className="ml-2 text-fg-subtle">{t.suggested}</span>}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <p className="text-xs text-fg-subtle">{t.lectureGroupsHint}</p>
    </div>
  )
}

function CandidateRow({
  c,
  state,
  draft,
  setDraft,
  disabled,
}: {
  c: Candidate
  state: ElectiveOffers
  draft: Draft
  setDraft: (fn: (d: Draft) => Draft) => void
  disabled: boolean
}) {
  const t = copy.classes.offerElectives
  const d = draft.offers[c.course_id] ?? { offered: false, enrolled: '' }
  const name = c.code ? `${c.code} ${c.name}` : c.name
  const off = c.no_classes
  const update = (patch: Partial<typeof d>) =>
    setDraft((x) => ({
      ...x,
      offers: { ...x.offers, [c.course_id]: { ...(x.offers[c.course_id] ?? d), ...patch } },
    }))
  return (
    <li className="py-1.5">
      <div className="flex items-center gap-3">
        <Checkbox
          checked={d.offered}
          disabled={(off && !d.offered) || disabled}
          aria-label={t.offerRow(name)}
          onCheckedChange={(v) => update({ offered: v === true })}
        />
        <span className="w-20 shrink-0 text-[13px] text-fg-muted tabular">{c.code ?? ''}</span>
        <span className="min-w-0 flex-1">
          <span className={cn('block truncate text-ink', off && 'text-fg-subtle')}>{c.name}</span>
          {off && <span className="block text-xs text-fg-subtle">{t.noClassesNote}</span>}
          {!off && d.offered && c.placed && (
            <span className="block text-xs text-fg-subtle">{t.placedNote}</span>
          )}
        </span>
        <span className="w-28 shrink-0 text-[13px] text-fg-muted tabular">{periodsLabel(c)}</span>
        <Input
          className="w-24 shrink-0"
          inputMode="numeric"
          placeholder={t.students}
          aria-label={t.studentsFor(name)}
          value={d.enrolled}
          disabled={!d.offered || off || disabled}
          onChange={(e) => update({ enrolled: digits(e.target.value) })}
        />
      </div>
      <LectureGroups c={c} name={name} state={state} d={d} update={update} disabled={disabled} />
    </li>
  )
}

function OffersForm({
  state,
  label,
  save,
  onClose,
}: {
  state: ElectiveOffers
  label: string
  save: ReturnType<typeof useSaveElectiveOffers>
  onClose: () => void
}) {
  const t = copy.classes.offerElectives
  const [draft, setDraftState] = useState<Draft>(() => draftFrom(state))
  const setDraft = (fn: (d: Draft) => Draft) => {
    if (save.isError) save.reset()
    setDraftState(fn)
  }
  const dirty = isDirty(state, draft)
  const check = checkSeats(state, draft)
  const sections = groupCandidates(state.candidates, (c) => !!draft.offers[c.course_id]?.offered)
  const busy = save.isPending

  const setAll = (rows: Candidate[], offered: boolean) =>
    setDraft((x) => {
      const offers = { ...x.offers }
      for (const r of rows) {
        if (offered && r.no_classes) continue
        offers[r.course_id] = { ...(offers[r.course_id] ?? { enrolled: '' }), offered }
      }
      return { ...x, offers }
    })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t.title(label)}</DialogTitle>
        <DialogDescription>{t.intro}</DialogDescription>
      </DialogHeader>
      <div className="flex max-h-[50vh] flex-col gap-5 overflow-y-auto pr-1">
        {state.tracks.length > 0 && (
          <section aria-label={t.tracksTitle} className="flex flex-col gap-2">
            <h3 className="font-medium text-ink">{t.tracksTitle}</h3>
            <ul className="flex flex-col gap-1.5">
              {state.tracks.map((tr) => (
                <li key={tr.track} className="flex flex-wrap items-center gap-3">
                  <span className="w-20 shrink-0 text-[13px] font-medium text-ink">
                    {t.trackName(tr.track)}
                  </span>
                  <Input
                    className="w-24"
                    inputMode="numeric"
                    placeholder={t.students}
                    aria-label={t.trackStudents(tr.track)}
                    value={draft.tracks[tr.track] ?? ''}
                    disabled={busy}
                    onChange={(e) =>
                      setDraft((x) => ({
                        ...x,
                        tracks: { ...x.tracks, [tr.track]: digits(e.target.value) },
                      }))
                    }
                  />
                  <span className="text-[13px] text-fg-muted">
                    {t.takes(tr.electives)}
                    {tr.extra_credits > 0 && `, ${t.extraCredits(tr.extra_credits)}`}
                  </span>
                </li>
              ))}
            </ul>
            <p className="text-[13px] text-fg-subtle">{t.tracksHint}</p>
          </section>
        )}
        {sections.map((s) => (
          <section key={s.kind} aria-label={t.sections[s.kind]} className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center gap-3">
              <h3 className="font-medium text-ink">{t.sections[s.kind]}</h3>
              <span className="text-[13px] text-fg-muted tabular">
                {t.tickedOf(s.ticked, s.total)}
              </span>
              <span className="ml-auto flex gap-1">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => setAll(s.rows, true)}
                >
                  {t.tickAll}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => setAll(s.rows, false)}
                >
                  {t.clear}
                </Button>
              </span>
            </div>
            {s.kind === 'other' && <p className="text-[13px] text-fg-subtle">{t.otherNote}</p>}
            {s.parts.map((p) => (
              <div key={p.group || '_'}>
                {s.grouped && (
                  <h4 className="mt-1 text-xs font-medium text-fg-subtle">
                    {p.group || t.noGroup}
                  </h4>
                )}
                <ul className="divide-y divide-border">
                  {p.rows.map((c) => (
                    <CandidateRow
                      key={c.course_id}
                      c={c}
                      state={state}
                      draft={draft}
                      setDraft={setDraft}
                      disabled={busy}
                    />
                  ))}
                </ul>
              </div>
            ))}
          </section>
        ))}
      </div>
      {check.lines.length > 0 && (
        <div
          role="status"
          aria-label={t.checkTitle}
          className="flex flex-col gap-1 rounded-md bg-surface-2 px-3 py-2 text-[13px]"
        >
          {check.lines.map((l, i) => (
            <p key={i} className={toneClass[l.tone]}>
              {l.text}
            </p>
          ))}
        </div>
      )}
      {save.isError && (
        <p role="alert" className="rounded-md bg-clash-tint px-3 py-2 text-clash-text">
          {errorMessage(save.error)}
        </p>
      )}
      <DialogFooter>
        <Button variant="outline" onClick={onClose} disabled={busy}>
          {copy.common.cancel}
        </Button>
        <Button
          disabled={!dirty || busy}
          onClick={() => save.mutate(buildBody(state, draft), { onSuccess: onClose })}
        >
          {busy && <Loader2 className="animate-spin" />}
          {busy ? t.saving : t.save}
        </Button>
      </DialogFooter>
    </>
  )
}

/** Loads the state while the dialog is open, so every opening starts from what the server has. */
function OffersBody({
  cohort,
  save,
  onClose,
}: {
  cohort: CohortDetail
  save: ReturnType<typeof useSaveElectiveOffers>
  onClose: () => void
}) {
  const t = copy.classes.offerElectives
  const q = useElectiveOffers(cohort.id)
  if (q.data)
    return <OffersForm state={q.data} label={q.data.label} save={save} onClose={onClose} />
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t.title(cohort.display_name)}</DialogTitle>
        <DialogDescription>{t.intro}</DialogDescription>
      </DialogHeader>
      {q.isLoading ? (
        <Loading label={t.loading} />
      ) : (
        <ErrorState error={q.error} onRetry={() => void q.refetch()} />
      )}
      <DialogFooter>
        <Button variant="outline" onClick={onClose}>
          {copy.common.cancel}
        </Button>
      </DialogFooter>
    </>
  )
}

export function ElectiveOffersDialog({
  cohort,
  open,
  onOpenChange,
}: {
  cohort: CohortDetail
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const save = useSaveElectiveOffers(cohort.id)
  // Esc and a click outside must not close the dialog while the save runs.
  const guarded = (o: boolean) => {
    if (!o && save.isPending) return
    if (!o) save.reset()
    onOpenChange(o)
  }
  return (
    <Dialog open={open} onOpenChange={guarded}>
      <DialogContent className="sm:max-w-3xl">
        <OffersBody cohort={cohort} save={save} onClose={() => guarded(false)} />
      </DialogContent>
    </Dialog>
  )
}
