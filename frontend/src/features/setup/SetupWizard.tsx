/**
 * First-run wizard (spec 11.3): welcome, institution, first term, time grid, halls,
 * then land on Home. Each step saves as it goes.
 * Depends on: features/settings forms, HallsQuickAdd, lib/api.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Check, FileSpreadsheet, FlaskConical, PartyPopper, PencilLine } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { Button } from '@/components/ui/button'
import { useDemoActions } from '@/features/offerings/api'
import { toast } from 'sonner'
import { InstitutionForm } from '@/features/settings/InstitutionForm'
import { TermForm } from '@/features/settings/TermForm'
import { TimeGridEditor } from '@/features/settings/TimeGridEditor'
import { api, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

import { HallsQuickAdd } from './HallsQuickAdd'
import { SetupLayout } from './SetupLayout'

const STEPS = ['welcome', 'institution', 'term', 'timeGrid', 'halls', 'start', 'done'] as const
type Step = (typeof STEPS)[number]

function Stepper({ current }: { current: number }) {
  return (
    <ol className="mb-8 flex flex-wrap items-center gap-2" aria-label={copy.setup.title}>
      {STEPS.map((s, i) => (
        <li
          key={s}
          className="flex items-center gap-2"
          aria-current={i === current ? 'step' : undefined}
        >
          <span
            className={cn(
              'grid size-7 place-items-center rounded-full text-xs font-medium tabular',
              i < current && 'bg-primary text-primary-foreground',
              i === current && 'bg-selected text-selected-fg ring-2 ring-primary',
              i > current && 'bg-surface-3 text-fg-muted',
            )}
          >
            {i < current ? <Check className="size-4" aria-hidden /> : i + 1}
          </span>
          <span className={cn('text-sm', i === current ? 'font-medium text-fg' : 'text-fg-muted')}>
            {copy.setup.steps[s]}
          </span>
          {i < STEPS.length - 1 && <span className="mx-1 h-px w-6 bg-border-strong" aria-hidden />}
        </li>
      ))}
    </ol>
  )
}

function WelcomeStep({ onDone }: { onDone: () => void }) {
  return (
    <div className="flex flex-col items-start gap-6">
      <div>
        <h1 className="text-[28px] leading-tight font-normal text-ink">
          {copy.setup.welcome.title}
        </h1>
        <p className="mt-3 max-w-prose text-fg-muted">{copy.setup.welcome.intro}</p>
      </div>
      <Button onClick={onDone}>{copy.setup.welcome.next}</Button>
    </div>
  )
}

function StartStep({
  termId,
  onChosen,
}: {
  termId: number
  onChosen: (to: string | null) => void
}) {
  const demo = useDemoActions()
  const cards = [
    {
      key: 'import',
      icon: FileSpreadsheet,
      title: copy.setupNext.importTitle,
      body: copy.setupNext.importBody,
    },
    {
      key: 'manual',
      icon: PencilLine,
      title: copy.setupNext.manualTitle,
      body: copy.setupNext.manualBody,
    },
    {
      key: 'demo',
      icon: FlaskConical,
      title: copy.setupNext.demoTitle,
      body: copy.setupNext.demoBody,
    },
  ] as const
  const choose = (key: (typeof cards)[number]['key']) => {
    if (key === 'import') return onChosen('/import-export')
    if (key === 'manual') return onChosen('/teachers')
    demo.load.mutate(
      { term_id: termId, scale: 'small' },
      { onSuccess: () => onChosen('/'), onError: (e) => toast.error(errorMessage(e)) },
    )
  }
  return (
    <>
      <StepIntro title={copy.setupNext.title} intro={copy.setupNext.intro} />
      <div className="grid gap-4 sm:grid-cols-3">
        {cards.map((c) => (
          <button
            key={c.key}
            type="button"
            disabled={demo.load.isPending}
            onClick={() => choose(c.key)}
            className="flex flex-col items-start gap-2 rounded-xl bg-surface p-5 text-left transition-shadow hover:shadow-2 disabled:opacity-60"
          >
            <c.icon className="size-6 text-primary" aria-hidden />
            <span className="font-medium text-ink">{c.title}</span>
            <span className="text-[13px] text-fg-muted">
              {demo.load.isPending && c.key === 'demo' ? copy.demo.loading : c.body}
            </span>
          </button>
        ))}
      </div>
    </>
  )
}

function StepIntro({ title, intro }: { title: string; intro: string }) {
  return (
    <div className="mb-6">
      <h1 className="text-[28px] leading-tight font-normal text-ink">{title}</h1>
      <p className="mt-1 max-w-3xl text-fg-muted">{intro}</p>
    </div>
  )
}

export function SetupWizard() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { term } = useCurrentTerm()
  const [destination, setDestination] = useState('/')
  const [index, setIndex] = useState(0)
  const step: Step = STEPS[index]
  const next = () => setIndex((i) => Math.min(i + 1, STEPS.length - 1))
  const finish = useMutation({
    mutationFn: () => unwrap(api.POST('/api/setup/complete')),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['setup-status'] })
      navigate(destination)
    },
  })

  return (
    <SetupLayout wide>
      <p className="mb-2 text-[13px] text-fg-subtle">
        {copy.setup.stepOf(index + 1, STEPS.length)}
      </p>
      <Stepper current={index} />
      {step === 'welcome' && <WelcomeStep onDone={next} />}
      {step === 'institution' && (
        <>
          <StepIntro title={copy.setup.institution.title} intro={copy.setup.institution.intro} />
          <InstitutionForm mode="wizard" onSaved={next} term={term} />
        </>
      )}
      {step === 'term' && (
        <>
          <StepIntro title={copy.setup.term.title} intro={copy.setup.term.intro} />
          <TermForm term={term} mode="wizard" onSaved={next} />
        </>
      )}
      {step === 'timeGrid' && term && (
        <>
          <StepIntro title={copy.setup.timeGrid.title} intro={copy.setup.timeGrid.intro} />
          <TimeGridEditor termId={term.id} mode="wizard" onSaved={next} />
        </>
      )}
      {step === 'halls' && (
        <>
          <StepIntro title={copy.setup.halls.title} intro={copy.setup.halls.intro} />
          <HallsQuickAdd onDone={next} />
        </>
      )}
      {step === 'start' && term && (
        <StartStep
          termId={term.id}
          onChosen={(to) => {
            setDestination(to ?? '/')
            next()
          }}
        />
      )}
      {step === 'done' && (
        <div className="flex flex-col items-start gap-4">
          <span className="grid size-14 place-items-center rounded-full bg-success-tint text-success">
            <PartyPopper className="size-6" aria-hidden />
          </span>
          <StepIntro title={copy.setup.done.title} intro={copy.setup.done.intro} />
          <Button size="lg" disabled={finish.isPending} onClick={() => finish.mutate()}>
            {copy.setup.done.goHome}
          </Button>
        </div>
      )}
      {index > 1 && step !== 'done' && (
        <Button variant="subtle" className="mt-6" onClick={() => setIndex(index - 1)}>
          {copy.common.back}
        </Button>
      )}
    </SetupLayout>
  )
}
