/**
 * Class settings for M.Com style terms: which class's lectures these students attend, which
 * halls their tutorials prefer, whether small tutorials may use a faculty cabin, and the
 * "Structure": tracks with their number of electives, the credits that are not on the timetable
 * (project work) and, for research students, the section they sit in.
 * Depends on: features/classes/api, features/master/api (halls), components/common.
 */
import { Plus, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ChipToggleGroup } from '@/components/common/ChipToggleGroup'
import { Field } from '@/components/common/Field'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { useHalls } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { type CohortDetail, useCohorts, useCohortMutations } from './api'

type TrackRow = { track: string; electives: string; extra: string; section: string }
const NONE = '__none'

type Rules = {
  credits?: number
  electives?: number
  extra_credits?: number
  tracks?: Record<string, { electives?: number; extra_credits?: number; section?: string }>
}

function rowsOf(rules: Rules | null | undefined): TrackRow[] {
  return Object.entries(rules?.tracks ?? {})
    .sort()
    .map(([k, v]) => ({
      track: k.replace(/^T/i, ''),
      electives: String(v.electives ?? ''),
      extra: String(v.extra_credits ?? 0),
      section: v.section ?? '',
    }))
}

export function ClassStructure({ cohort }: { cohort: CohortDetail }) {
  const m = useCohortMutations(cohort.id)
  const classes = useCohorts(cohort.term_id)
  const halls = useHalls()
  const rules = (cohort.track_rules ?? null) as Rules | null
  const [lecturesWith, setLecturesWith] = useState<string>(
    cohort.lectures_with ? String(cohort.lectures_with) : NONE,
  )
  const [tutorialHalls, setTutorialHalls] = useState<string[]>(
    (cohort.tutorial_halls ?? []).map(String),
  )
  const [cabins, setCabins] = useState(cohort.tutorial_cabin_allowed ?? true)
  const [hasTracks, setHasTracks] = useState(!!rules?.tracks)
  const [credits, setCredits] = useState(String(rules?.credits ?? ''))
  const [plainElectives, setPlainElectives] = useState(
    rules && !rules.tracks ? String(rules.electives ?? '') : '',
  )
  const [plainExtra, setPlainExtra] = useState(
    rules && !rules.tracks ? String(rules.extra_credits ?? 0) : '0',
  )
  const [tracks, setTracks] = useState<TrackRow[]>(rowsOf(rules))

  const buildRules = (): Rules | null => {
    if (hasTracks) {
      const out: NonNullable<Rules['tracks']> = {}
      for (const r of tracks) {
        out[`T${r.track}`] = {
          electives: Number(r.electives) || 0,
          extra_credits: Number(r.extra) || 0,
          ...(r.section.trim() ? { section: r.section.trim() } : {}),
        }
      }
      return Object.keys(out).length ? { credits: Number(credits) || 22, tracks: out } : null
    }
    if (!plainElectives.trim()) return null
    return {
      credits: Number(credits) || 22,
      electives: Number(plainElectives),
      extra_credits: Number(plainExtra) || 0,
    }
  }
  const usedTracks = new Set(tracks.map((r) => r.track))
  const nextTrack = ['1', '2', '3'].find((n) => !usedTracks.has(n))
  const invalid = hasTracks && tracks.some((r) => !/^\d+$/.test(r.electives.trim()))
  const others = (classes.data ?? []).filter((c) => c.id !== cohort.id)
  const save = () =>
    m.update.mutate(
      {
        rev: cohort.rev,
        lectures_with: lecturesWith === NONE ? null : Number(lecturesWith),
        tutorial_halls: tutorialHalls.map(Number),
        tutorial_cabin_allowed: cabins,
        track_rules: buildRules(),
      },
      {
        onSuccess: () => toast.success(copy.common.saved),
        onError: (e) => toast.error(errorMessage(e)),
      },
    )

  return (
    <fieldset className="flex flex-col gap-5">
      <legend className="mb-1 text-sm font-medium">{copy.classes.structure.title}</legend>
      <p className="text-[13px] text-fg-subtle">{copy.classes.structure.intro}</p>

      <Field
        label={copy.classes.structure.lecturesWith}
        help={copy.classes.structure.lecturesWithHelp}
      >
        <Select value={lecturesWith} onValueChange={setLecturesWith}>
          <SelectTrigger className="w-72">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={NONE}>{copy.classes.structure.noClass}</SelectItem>
            {others.map((c) => (
              <SelectItem key={c.id} value={String(c.id)}>
                {c.display_name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>

      <div className="flex flex-col gap-1.5">
        <Label className="text-fg">{copy.classes.structure.tutorialHalls}</Label>
        <p className="text-[13px] text-fg-subtle">{copy.classes.structure.tutorialHallsHelp}</p>
        <ChipToggleGroup
          ariaLabel={copy.classes.structure.tutorialHalls}
          options={(halls.data ?? []).map((h) => ({ value: String(h.id), label: h.name }))}
          value={tutorialHalls}
          onChange={setTutorialHalls}
        />
      </div>

      <div className="flex items-center gap-2">
        <Switch id="cabins" checked={cabins} onCheckedChange={setCabins} />
        <Label htmlFor="cabins" className="font-normal">
          {copy.classes.structure.cabins}
        </Label>
      </div>

      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <Switch
            id="has-tracks"
            checked={hasTracks}
            onCheckedChange={(v) => {
              setHasTracks(v)
              if (v && tracks.length === 0)
                setTracks([{ track: '1', electives: '', extra: '0', section: '' }])
            }}
          />
          <Label htmlFor="has-tracks" className="font-normal">
            {copy.classes.structure.hasTracks}
          </Label>
        </div>
        <Field label={copy.classes.structure.credits} help={copy.classes.structure.creditsHelp}>
          <Input
            className="w-24 tabular"
            inputMode="numeric"
            value={credits}
            placeholder="22"
            onChange={(e) => setCredits(e.target.value)}
          />
        </Field>
        {hasTracks ? (
          <div className="flex flex-col gap-2">
            {tracks.map((r, i) => (
              <div key={r.track + i} className="flex flex-wrap items-center gap-2">
                <span className="w-16 font-medium">{copy.classes.trackOption(r.track)}</span>
                <Input
                  className="w-20 tabular"
                  inputMode="numeric"
                  value={r.electives}
                  aria-label={`${copy.classes.trackOption(r.track)}: ${copy.classes.structure.electives}`}
                  onChange={(e) =>
                    setTracks(
                      tracks.map((x, j) => (j === i ? { ...x, electives: e.target.value } : x)),
                    )
                  }
                />
                <span className="text-[13px] text-fg-subtle">
                  {copy.classes.structure.electives}
                </span>
                <Input
                  className="w-20 tabular"
                  inputMode="numeric"
                  value={r.extra}
                  aria-label={`${copy.classes.trackOption(r.track)}: ${copy.classes.structure.extra}`}
                  onChange={(e) =>
                    setTracks(tracks.map((x, j) => (j === i ? { ...x, extra: e.target.value } : x)))
                  }
                />
                <span className="text-[13px] text-fg-subtle">{copy.classes.structure.extra}</span>
                <Input
                  className="w-20"
                  value={r.section}
                  placeholder={copy.classes.structure.sectionPlaceholder}
                  aria-label={`${copy.classes.trackOption(r.track)}: ${copy.classes.structure.section}`}
                  onChange={(e) =>
                    setTracks(
                      tracks.map((x, j) => (j === i ? { ...x, section: e.target.value } : x)),
                    )
                  }
                />
                <span className="text-[13px] text-fg-subtle">{copy.classes.structure.section}</span>
                <Button
                  type="button"
                  variant="subtle"
                  size="icon-sm"
                  aria-label={`${copy.common.remove} ${copy.classes.trackOption(r.track)}`}
                  onClick={() => setTracks(tracks.filter((_, j) => j !== i))}
                >
                  <X />
                </Button>
              </div>
            ))}
            {nextTrack && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="self-start"
                onClick={() =>
                  setTracks([
                    ...tracks,
                    { track: nextTrack, electives: '', extra: '0', section: '' },
                  ])
                }
              >
                <Plus />
                {copy.classes.structure.addTrack}
              </Button>
            )}
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <Input
              className="w-20 tabular"
              inputMode="numeric"
              value={plainElectives}
              aria-label={copy.classes.structure.electives}
              onChange={(e) => setPlainElectives(e.target.value)}
            />
            <span className="text-[13px] text-fg-subtle">{copy.classes.structure.electives}</span>
            <Input
              className="w-20 tabular"
              inputMode="numeric"
              value={plainExtra}
              aria-label={copy.classes.structure.extra}
              onChange={(e) => setPlainExtra(e.target.value)}
            />
            <span className="text-[13px] text-fg-subtle">{copy.classes.structure.extra}</span>
          </div>
        )}
      </div>
      <Button className="self-start" disabled={invalid || m.update.isPending} onClick={save}>
        {copy.common.save}
      </Button>
    </fieldset>
  )
}
