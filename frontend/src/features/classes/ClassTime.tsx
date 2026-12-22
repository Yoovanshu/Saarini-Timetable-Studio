/** When a class may have lectures (time window) and its availability painter; plus its load. */
import { useState } from 'react'
import { toast } from 'sonner'

import { AvailabilityPainter } from '@/components/common/AvailabilityPainter'
import { Label } from '@/components/ui/label'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { type CohortDetail, useClassLoad, useCohortMutations } from './api'

const NONE = '__none'

export function ClassTime({ cohort }: { cohort: CohortDetail }) {
  const m = useCohortMutations(cohort.id)
  const tmpl = useTimeTemplate(cohort.term_id)
  const w = (cohort.time_window ?? {}) as {
    earliest_period?: number
    latest_period?: number
    strength?: string
  }
  const [earliest, setEarliest] = useState(w.earliest_period ? String(w.earliest_period) : NONE)
  const [latest, setLatest] = useState(w.latest_period ? String(w.latest_period) : NONE)
  const [strength, setStrength] = useState(w.strength === 'must' ? 'must' : 'high')
  const periods = tmpl.data?.periods ?? []
  const pick = (label: string, value: string, set: (v: string) => void) => (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      <Select value={value} onValueChange={set}>
        <SelectTrigger className="w-40">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>{copy.classes.noWindow}</SelectItem>
          {periods.map((p) => (
            <SelectItem key={String(p.index)} value={String(p.index)}>
              {String(p.label)} ({String(p.start)})
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
  return (
    <div className="flex flex-col gap-8">
      <section className="flex flex-col gap-3">
        <p className="text-fg-muted">{copy.classes.timeIntro}</p>
        <div className="flex flex-wrap items-end gap-4">
          {pick(copy.classes.earliest, earliest, setEarliest)}
          {pick(copy.classes.latest, latest, setLatest)}
          <div className="flex flex-col gap-1.5">
            <Label>{copy.classes.windowStrength}</Label>
            <Select value={strength} onValueChange={setStrength}>
              <SelectTrigger className="w-32">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="must">{copy.classes.windowMust}</SelectItem>
                <SelectItem value="high">{copy.classes.windowPrefer}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <Button
            onClick={() =>
              m.update.mutate(
                {
                  rev: cohort.rev,
                  time_window:
                    earliest === NONE && latest === NONE
                      ? null
                      : {
                          earliest_period: earliest === NONE ? null : Number(earliest),
                          latest_period: latest === NONE ? null : Number(latest),
                          strength,
                        },
                },
                {
                  onSuccess: () => toast.success(copy.common.saved),
                  onError: (e) => toast.error(errorMessage(e)),
                },
              )
            }
          >
            {copy.common.save}
          </Button>
        </div>
      </section>
      <section className="flex flex-col gap-3">
        <h3 className="font-medium text-ink">{copy.classes.availabilityTitle}</h3>
        <AvailabilityPainter ownerType="cohort" ownerId={cohort.id} />
      </section>
    </div>
  )
}

export function LoadBar({ used, available }: { used: number; available: number }) {
  const pct = available ? Math.min(100, Math.round((used / available) * 100)) : 0
  const over = used > available
  return (
    <div className="flex items-center gap-3">
      <div
        className="h-2 w-48 overflow-hidden rounded-full bg-surface-3"
        role="img"
        aria-label={copy.classes.loadBar(used, available)}
      >
        <div
          className={
            over ? 'h-full bg-clash' : pct > 85 ? 'h-full bg-warning' : 'h-full bg-primary'
          }
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className={over ? 'text-clash-text tabular' : 'text-fg-muted tabular'}>
        {copy.classes.loadBar(used, available)}
      </span>
    </div>
  )
}

export function ClassLoad({ cohort }: { cohort: CohortDetail }) {
  const { data } = useClassLoad(cohort.term_id)
  const row = data?.find((l) => l.cohort_id === cohort.id)
  return (
    <div className="flex flex-col gap-3">
      <p className="text-fg-muted">{copy.classes.loadIntro}</p>
      {row && <LoadBar used={row.max_periods} available={row.available_periods} />}
    </div>
  )
}
