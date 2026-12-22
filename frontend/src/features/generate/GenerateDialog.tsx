/**
 * Generate dialog (spec 11.4): 1 pre-checks, 2 options (mode, time, where to put the result,
 * place as many as possible, another variation), 3 live progress with "Stop and keep best",
 * 4 summary with unplaced explanations and "Open timetable". Mounted once in the app shell;
 * opened from Home, the timetable toolbar and the Fix button on clashes.
 * Depends on: features/generate/api, features/timetable/{api,store}, offerings/api (precheck).
 */
import { CircleAlert, CircleCheck, Loader2, Square, Wand2 } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router'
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
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Switch } from '@/components/ui/switch'
import { usePrecheck } from '@/features/offerings/api'
import { useBoard, usePlacements, useVersionActions, useVersions } from '@/features/timetable/api'
import { useWorkspace } from '@/features/timetable/store'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

import { type JobIn, useCancelJob, useGenerateStore, useJobStream, useStartJob } from './api'

type Mode = NonNullable<JobIn['mode']>
type Budget = NonNullable<JobIn['budget']>
type Target = NonNullable<JobIn['target']>

const MODES: Mode[] = ['keep_locked', 'place_selected', 'repair', 'improve', 'fresh']
const BUDGETS: Budget[] = ['quick', 'standard', 'thorough']

function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2) return null
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const pts = values
    .map((v, i) => `${(i / (values.length - 1)) * 160},${36 - ((v - min) / span) * 32}`)
    .join(' ')
  return (
    <svg width="160" height="40" viewBox="0 0 160 40" aria-hidden className="text-primary">
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth="2" />
    </svg>
  )
}

function Stepper({ step }: { step: number }) {
  return (
    <ol className="flex gap-2 text-xs" aria-label={copy.generate.title}>
      {copy.generate.steps.map((label, i) => (
        <li
          key={label}
          aria-current={i === step ? 'step' : undefined}
          className={cn(
            'flex items-center gap-1.5 rounded-full px-2.5 py-1',
            i === step ? 'bg-selected font-medium text-selected-fg' : 'text-fg-muted',
          )}
        >
          <span className="tabular">{i + 1}</span>
          {label}
        </li>
      ))}
    </ol>
  )
}

export function GenerateDialog() {
  const nonce = useGenerateStore((g) => g.nonce)
  return <GenerateDialogInner key={nonce} />
}

function GenerateDialogInner() {
  const g = useGenerateStore()
  const navigate = useNavigate()
  const { term } = useCurrentTerm()
  const versions = useVersions(term?.id)
  const actions = useVersionActions(term?.id)
  const versionByTerm = useWorkspace((s) => s.versionByTerm)
  const setVersion = useWorkspace((s) => s.setVersion)
  const pre = usePrecheck(g.open ? term?.id : undefined)
  const board = useBoard(g.open ? term?.id : undefined)
  const start = useStartJob()
  const cancel = useCancelJob()
  const job = useJobStream(g.jobId)
  const [step, setStep] = useState(g.preset.mode ? 1 : 0)
  const [mode, setMode] = useState<Mode>(g.preset.mode ?? 'keep_locked')
  const [budget, setBudget] = useState<Budget>('quick')
  const [target, setTarget] = useState<Target>(g.preset.target ?? 'new')
  const [allow, setAllow] = useState(true)
  const [variation, setVariation] = useState(false)

  const list = versions.data ?? []
  const version =
    list.find((v) => term && v.id === versionByTerm[term.id]) ??
    list.find((v) => v.status === 'draft') ??
    list[0]
  const running = job && !['done', 'stopped', 'failed'].includes(job.status)
  const shownStep = job ? (running ? 2 : 3) : step
  const sessions = pre.data?.counts.sessions ?? 0
  const labels = new Map((board.data?.sessions ?? []).map((s) => [s.id, s.label]))
  // Lectures are placed but tutorials are not: offer to place them around the lectures
  const placements = usePlacements(g.open ? version?.id : undefined)
  const placedIds = new Set((placements.data ?? []).map((p) => p.session_id))
  const boardSessions = board.data?.sessions ?? []
  const around =
    boardSessions.some((x) => x.kind === 'tutorial' && x.auto_group && !placedIds.has(x.id)) &&
    boardSessions.some((x) => x.kind === 'lecture' && placedIds.has(x.id))

  const go = async (again = false, aroundLectures = false) => {
    if (!term) return
    try {
      let v = version
      if (!v) v = await actions.create.mutateAsync(copy.timetable.draftName(1))
      const j = await start.mutateAsync({
        version_id: v.id,
        mode: aroundLectures ? 'place_selected' : mode,
        budget,
        target: aroundLectures ? 'new' : v.status === 'draft' ? target : 'new',
        allow_unplaced: allow,
        variation: again || variation,
        session_ids: aroundLectures ? [] : (g.preset.sessionIds ?? []),
        regroup: true,
      })
      g.setJob(j.id)
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  const s = job?.summary as
    | {
        sessions: number
        placed: number
        unplaced: number
        clashes: number
        warnings: number
        preferences_met: number | null
        moved: number
        explanations: Record<string, string>
        tutorial_groups?: {
          groups: number
          created: number
          changed: number
          removed: number
          problems: string[]
          waiting: string[]
        }
      }
    | undefined
  const progress = job?.progress
  const budgetSeconds = job?.budget || 30
  const saving = job?.status === 'saving'
  const pct = saving ? 99 : Math.min(98, Math.round(((job?.elapsed ?? 0) / budgetSeconds) * 100))
  const left = saving ? 0 : Math.max(0, budgetSeconds - (job?.elapsed ?? 0))

  return (
    <Dialog open={g.open} onOpenChange={(o) => !o && !running && g.close()}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{copy.generate.title}</DialogTitle>
          <DialogDescription className="sr-only">
            {copy.generate.steps[shownStep]}
          </DialogDescription>
          <Stepper step={shownStep} />
        </DialogHeader>

        {shownStep === 0 && (
          <div className="flex flex-col gap-3">
            <p className="text-[13px] text-fg-muted">{copy.generate.checkIntro}</p>
            {sessions === 0 ? (
              <p className="text-fg">{copy.generate.noSessions}</p>
            ) : (
              <p className="flex items-center gap-2 font-medium text-ink">
                {pre.data?.errors ? (
                  <CircleAlert className="size-5 text-clash" aria-hidden />
                ) : (
                  <CircleCheck className="size-5 text-success" aria-hidden />
                )}
                {pre.data?.errors
                  ? copy.generate.checkErrors(pre.data.errors)
                  : copy.generate.checkReady}
              </p>
            )}
            <ul className="flex max-h-56 flex-col gap-1 overflow-y-auto">
              {(pre.data?.checks ?? [])
                .filter((c) => c.severity === 'error')
                .slice(0, 12)
                .map((c) => (
                  <li key={c.key} className="rounded-md bg-surface-2 px-3 py-2 text-[13px]">
                    {c.message}
                  </li>
                ))}
            </ul>
          </div>
        )}

        {shownStep === 1 && (
          <div className="flex flex-col gap-5">
            {around && (
              <section className="flex flex-col items-start gap-2 rounded-lg bg-primary-tint p-4">
                <h3 className="font-medium text-primary-text">{copy.generate.around}</h3>
                <p className="text-[13px] text-fg-muted">{copy.generate.aroundHelp}</p>
                <Button
                  variant="tonal"
                  disabled={start.isPending}
                  onClick={() => void go(false, true)}
                >
                  <Wand2 />
                  {copy.generate.around}
                </Button>
              </section>
            )}
            <fieldset className="flex flex-col gap-2">
              <legend className="mb-1 text-sm font-medium text-ink">{copy.generate.mode}</legend>
              {g.preset.sessionIds?.length ? (
                <p className="text-[13px] text-fg-muted">
                  {copy.generate.selected(g.preset.sessionIds.length)}
                </p>
              ) : null}
              <RadioGroup value={mode} onValueChange={(v) => setMode(v as Mode)}>
                {MODES.map((m) => (
                  <div key={m} className="flex items-start gap-2">
                    <RadioGroupItem value={m} id={`mode-${m}`} className="mt-0.5" />
                    <Label htmlFor={`mode-${m}`} className="flex flex-col items-start font-normal">
                      <span className="text-fg">{copy.generate.modes[m]}</span>
                      <span className="text-xs text-fg-muted">{copy.generate.modeHelp[m]}</span>
                    </Label>
                  </div>
                ))}
              </RadioGroup>
            </fieldset>
            <div className="grid gap-5 sm:grid-cols-2">
              <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 text-sm font-medium text-ink">{copy.generate.time}</legend>
                <RadioGroup value={budget} onValueChange={(v) => setBudget(v as Budget)}>
                  {BUDGETS.map((b) => (
                    <div key={b} className="flex items-center gap-2">
                      <RadioGroupItem value={b} id={`budget-${b}`} />
                      <Label htmlFor={`budget-${b}`} className="font-normal">
                        {copy.generate.budgets[b]}
                      </Label>
                    </div>
                  ))}
                </RadioGroup>
              </fieldset>
              <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 text-sm font-medium text-ink">
                  {copy.generate.target}
                </legend>
                <RadioGroup value={target} onValueChange={(v) => setTarget(v as Target)}>
                  {(['new', 'current'] as const).map((t) => (
                    <div key={t} className="flex items-center gap-2">
                      <RadioGroupItem
                        value={t}
                        id={`target-${t}`}
                        disabled={t === 'current' && version?.status !== 'draft'}
                      />
                      <Label htmlFor={`target-${t}`} className="font-normal">
                        {copy.generate.targets[t]}
                        {t === 'current' && version ? ` (${version.name})` : ''}
                      </Label>
                    </div>
                  ))}
                </RadioGroup>
              </fieldset>
            </div>
            <div className="flex flex-col gap-3">
              <div className="flex items-start gap-2">
                <Switch id="gen-allow" checked={allow} onCheckedChange={setAllow} />
                <Label htmlFor="gen-allow" className="flex flex-col items-start font-normal">
                  {copy.rules.allowUnplaced}
                  <span className="text-xs text-fg-muted">{copy.rules.allowUnplacedHelp}</span>
                </Label>
              </div>
              <div className="flex items-start gap-2">
                <Switch id="gen-variation" checked={variation} onCheckedChange={setVariation} />
                <Label htmlFor="gen-variation" className="flex flex-col items-start font-normal">
                  {copy.generate.variation}
                  <span className="text-xs text-fg-muted">{copy.generate.variationHelp}</span>
                </Label>
              </div>
            </div>
          </div>
        )}

        {shownStep === 2 && (
          <div className="flex flex-col gap-4">
            <p className="sr-only" role="status" aria-live="polite">
              {/* announced about every 10 percent, not every update */}
              {copy.generate.progress(Math.floor(pct / 10) * 10, left)}
            </p>
            <p className="flex items-center gap-2 font-medium text-ink">
              <Loader2 className="size-4 animate-spin" aria-hidden />
              {job?.status === 'saving'
                ? copy.generate.saving
                : progress
                  ? (copy.generate.stages[progress.stage] ?? copy.generate.running)
                  : copy.generate.running}
            </p>
            <div className="flex flex-col gap-1.5">
              <div
                className="h-3 overflow-hidden rounded-full bg-surface-3"
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={pct}
                aria-valuetext={copy.generate.progress(pct, left)}
                aria-label={copy.generate.running}
              >
                <div
                  className="h-full bg-primary transition-[width] duration-500"
                  style={{ width: `${pct}%` }}
                />
              </div>
              <div className="flex items-baseline justify-between text-[13px]">
                <span className="font-medium text-ink tabular">
                  {copy.generate.progress(pct, left)}
                </span>
                <span className="text-fg-subtle">{copy.generate.progressNote}</span>
              </div>
            </div>
            <dl className="grid grid-cols-4 gap-3 text-center">
              {[
                [copy.generate.placed, progress ? `${progress.placed} / ${job?.sessions}` : '–'],
                [copy.generate.unplaced, progress ? String(progress.unplaced) : '–'],
                [
                  copy.generate.score,
                  progress ? Math.round(progress.objective).toLocaleString() : '–',
                ],
                [copy.generate.elapsed, copy.generate.seconds(job?.elapsed ?? 0)],
              ].map(([k, v]) => (
                <div key={k} className="rounded-lg bg-surface-2 px-2 py-2.5">
                  <dt className="text-xs text-fg-muted">{k}</dt>
                  <dd className="text-lg font-medium text-ink tabular">{v}</dd>
                </div>
              ))}
            </dl>
            <div className="flex items-center justify-between gap-3">
              <Sparkline values={job?.history ?? []} />
              <span className="text-xs text-fg-subtle">{copy.generate.scoreHelp}</span>
            </div>
          </div>
        )}

        {shownStep === 3 && job && (
          <div className="flex flex-col gap-3">
            {job.status === 'failed' ? (
              <p className="flex items-center gap-2 text-clash-text" role="alert">
                <CircleAlert className="size-5" aria-hidden />
                {copy.generate.failed}: {job.error}
              </p>
            ) : (
              s && (
                <>
                  <p className="flex items-start gap-2 text-base font-medium text-ink">
                    <CircleCheck className="mt-0.5 size-5 shrink-0 text-success" aria-hidden />
                    <span>
                      {s.unplaced === 0
                        ? copy.generate.summaryAll(s.sessions)
                        : copy.generate.summarySome(s.placed, s.sessions)}{' '}
                      {copy.generate.summaryClashes(s.clashes)}{' '}
                      {s.preferences_met != null && copy.generate.summaryPrefs(s.preferences_met)}{' '}
                      {copy.generate.summaryWarnings(s.warnings)}
                      {job.mode === 'repair' && ` ${copy.generate.summaryMoved(s.moved)}`}
                    </span>
                  </p>
                  {job.status === 'stopped' && (
                    <p className="text-[13px] text-fg-muted">{copy.generate.stoppedNote}</p>
                  )}
                  {s.tutorial_groups && (
                    <div className="flex flex-col gap-1 text-[13px]">
                      {(s.tutorial_groups.groups > 0 ||
                        s.tutorial_groups.created > 0 ||
                        s.tutorial_groups.removed > 0) && (
                        <p className="text-fg-muted">
                          {copy.generate.groupsLine(
                            s.tutorial_groups.groups,
                            s.tutorial_groups.created,
                            s.tutorial_groups.changed,
                            s.tutorial_groups.removed,
                          )}
                        </p>
                      )}
                      {s.tutorial_groups.waiting.length > 0 && (
                        <p className="text-warning-text">
                          {copy.generate.groupsWaiting(s.tutorial_groups.waiting.join(', '))}
                        </p>
                      )}
                      {s.tutorial_groups.problems.map((m) => (
                        <p key={m} className="text-clash-text">
                          {m}
                        </p>
                      ))}
                    </div>
                  )}
                  {Object.keys(s.explanations ?? {}).length > 0 && (
                    <section>
                      <h3 className="mb-1.5 text-sm font-medium text-ink">
                        {copy.generate.couldntPlace}
                      </h3>
                      <ul className="flex max-h-60 flex-col gap-1 overflow-y-auto">
                        {Object.entries(s.explanations).map(([sid, text]) => (
                          <li key={sid} className="rounded-md bg-surface-2 px-3 py-2 text-[13px]">
                            <span className="font-medium">{labels.get(Number(sid)) ?? sid}</span>
                            <span className="text-fg-muted"> · {text}</span>
                          </li>
                        ))}
                      </ul>
                    </section>
                  )}
                </>
              )
            )}
          </div>
        )}

        <DialogFooter>
          {shownStep === 0 && (
            <>
              <Button variant="subtle" onClick={g.close}>
                {copy.common.cancel}
              </Button>
              <Button disabled={!sessions} onClick={() => setStep(1)}>
                {copy.common.next}
              </Button>
            </>
          )}
          {shownStep === 1 && (
            <>
              <Button variant="subtle" onClick={() => setStep(0)}>
                {copy.common.back}
              </Button>
              <Button disabled={start.isPending || !sessions} onClick={() => void go()}>
                <Wand2 />
                {copy.generate.start}
              </Button>
            </>
          )}
          {shownStep === 2 && job && (
            <Button
              variant="outline"
              disabled={cancel.isPending || job.status === 'saving'}
              onClick={() =>
                cancel.mutate(job.id, { onError: (e) => toast.error(errorMessage(e)) })
              }
            >
              <Square />
              {cancel.isSuccess ? copy.generate.stopping : copy.generate.stop}
            </Button>
          )}
          {shownStep === 3 && job && (
            <>
              <Button variant="subtle" onClick={g.close}>
                {copy.generate.close}
              </Button>
              {job.status !== 'failed' && (
                <Button variant="outline" onClick={() => void go(true)}>
                  {copy.generate.again}
                </Button>
              )}
              {job.version_id && (
                <Button
                  onClick={() => {
                    if (term && job.version_id) setVersion(term.id, job.version_id)
                    g.close()
                    navigate('/timetable')
                  }}
                >
                  {copy.generate.open}
                </Button>
              )}
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
