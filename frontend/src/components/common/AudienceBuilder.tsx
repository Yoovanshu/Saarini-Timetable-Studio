/**
 * Audience builder (spec 8.5): choose one or more classes, then narrow each by sections,
 * groups, "students taking" electives, or specific combinations. Shows the live result
 * ("Covers 17 combinations, 124 students (estimated), Sections A and B").
 * Depends on: features/classes/api (cohorts, cohort detail, audience compile), Combobox.
 */
import { Check, ChevronDown, Users, X } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  type Audience,
  type AudienceTerm,
  useAudience,
  useCohort,
  useCohorts,
} from '@/features/classes/api'
import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

import { Combobox } from './Combobox'

function Chip({
  on,
  onClick,
  children,
}: {
  on: boolean
  onClick: () => void
  children: React.ReactNode
}) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn(
        'inline-flex h-7 items-center gap-1 rounded-sm border px-2.5 text-[13px] transition-colors',
        on
          ? 'border-transparent bg-selected text-selected-fg'
          : 'border-input text-fg-muted hover:bg-surface-3',
      )}
    >
      {on && <Check className="size-3.5" aria-hidden />}
      {children}
    </button>
  )
}

function toggle(list: string[] | undefined, v: string): string[] {
  const l = list ?? []
  return l.includes(v) ? l.filter((x) => x !== v) : [...l, v]
}

export function clean(term: AudienceTerm): AudienceTerm {
  const t: AudienceTerm = { cohort: term.cohort }
  if (term.sections?.length) t.sections = term.sections
  if (term.electives?.length) t.electives = term.electives
  if (term.combinations?.length) t.combinations = term.combinations
  if (term.tracks?.length) t.tracks = term.tracks // dropping this would silently widen the audience
  const groups = Object.fromEntries(Object.entries(term.groups ?? {}).filter(([, v]) => v.length))
  if (Object.keys(groups).length) t.groups = groups
  return t
}

function TermEditor({
  term,
  onChange,
  onRemove,
  restrict,
}: {
  term: AudienceTerm
  onChange: (t: AudienceTerm) => void
  onRemove?: () => void
  restrict?: AudienceTerm
}) {
  const { data } = useCohort(term.cohort)
  const [comboOpen, setComboOpen] = useState(false)
  if (!data) return null
  const visibleSections = data.sections.filter(
    (s) => !s.is_hidden && (!restrict?.sections || restrict.sections.includes(s.name)),
  )
  const sets = data.group_sets.filter((g) => !['combinations', 'local_split'].includes(g.kind))
  const combos = data.group_sets.find((g) => g.kind === 'combinations')?.groups ?? []
  const set = (patch: Partial<AudienceTerm>) => onChange(clean({ ...term, ...patch }))
  const tracks = [...new Set(combos.map((g) => g.track).filter((x): x is string => !!x))].sort()
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border p-3">
      <div className="flex items-center gap-2">
        <Users className="size-4 text-fg-subtle" aria-hidden />
        <span className="flex-1 font-medium text-ink">{data.display_name}</span>
        <span className="text-[13px] text-fg-subtle">{copy.classes.students(data.strength)}</span>
        {onRemove && (
          <Button
            type="button"
            variant="subtle"
            size="icon-xs"
            aria-label={`${copy.common.remove} ${data.display_name}`}
            onClick={onRemove}
          >
            <X />
          </Button>
        )}
      </div>
      {visibleSections.length > 1 && (
        <div
          className="flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label={copy.audience.sections}
        >
          <span className="w-28 text-[13px] text-fg-muted">{copy.audience.sections}</span>
          {visibleSections.map((s) => (
            <Chip
              key={s.id}
              on={!!term.sections?.includes(s.name)}
              onClick={() => set({ sections: toggle(term.sections, s.name) })}
            >
              {s.name}
            </Chip>
          ))}
        </div>
      )}
      {sets.map((gs) => {
        const names = [...new Set(gs.groups.map((g) => g.name))]
        if (!names.length) return null
        const chosen = term.groups?.[String(gs.id)] ?? []
        return (
          <div
            key={gs.id}
            className="flex flex-wrap items-center gap-1.5"
            role="group"
            aria-label={gs.name}
          >
            <span className="w-28 truncate text-[13px] text-fg-muted" title={gs.name}>
              {gs.name}
            </span>
            {names.map((n) => (
              <Chip
                key={n}
                on={chosen.includes(n)}
                onClick={() =>
                  set({ groups: { ...(term.groups ?? {}), [String(gs.id)]: toggle(chosen, n) } })
                }
              >
                {n}
              </Chip>
            ))}
          </div>
        )
      })}
      {tracks.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label={copy.audience.tracks}
        >
          <span className="w-28 text-[13px] text-fg-muted">{copy.audience.tracks}</span>
          {tracks.map((tr) => (
            <Chip
              key={tr}
              on={!!term.tracks?.includes(tr)}
              onClick={() => set({ tracks: toggle(term.tracks, tr) })}
            >
              {copy.audience.trackName(tr)}
            </Chip>
          ))}
        </div>
      )}
      {data.options.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label={copy.audience.electives}
        >
          <span className="w-28 text-[13px] text-fg-muted">{copy.audience.electives}</span>
          {data.options.map((o) => (
            <Chip
              key={o.key}
              on={!!term.electives?.includes(o.key)}
              onClick={() => set({ electives: toggle(term.electives, o.key) })}
            >
              <span title={o.course_name}>{o.key}</span>
            </Chip>
          ))}
        </div>
      )}
      {combos.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="w-28 text-[13px] text-fg-muted">{copy.audience.combinations}</span>
          {(term.combinations ?? []).map((c) => (
            <Chip key={c} on onClick={() => set({ combinations: toggle(term.combinations, c) })}>
              {c}
            </Chip>
          ))}
          <Popover open={comboOpen} onOpenChange={setComboOpen}>
            <PopoverTrigger asChild>
              <Button type="button" variant="ghost" size="xs">
                {copy.common.add}
                <ChevronDown />
              </Button>
            </PopoverTrigger>
            <PopoverContent className="w-72 p-0" align="start">
              <Command>
                <CommandInput placeholder={copy.audience.combinationsSearch} />
                <CommandList>
                  <CommandEmpty>{copy.combobox.none}</CommandEmpty>
                  <CommandGroup>
                    {combos.map((g) => (
                      <CommandItem
                        key={g.id}
                        value={`${g.name} ${g.electives.join(' ')}`}
                        onSelect={() => set({ combinations: toggle(term.combinations, g.name) })}
                      >
                        <Check
                          className={cn(
                            'size-4',
                            term.combinations?.includes(g.name) ? 'opacity-100' : 'opacity-0',
                          )}
                          aria-hidden
                        />
                        <span className="flex-1">{g.name}</span>
                        <span className="text-xs text-fg-subtle tabular">{g.strength ?? ''}</span>
                      </CommandItem>
                    ))}
                  </CommandGroup>
                </CommandList>
              </Command>
            </PopoverContent>
          </Popover>
        </div>
      )}
    </div>
  )
}

export function AudienceResult({
  termId,
  audience,
}: {
  termId: number
  audience: Audience | null
}) {
  const { data, isFetching } = useAudience(termId, audience)
  const [open, setOpen] = useState(false)
  if (!audience?.any.length) return null
  if (!data) return <p className="text-[13px] text-fg-subtle">{copy.common.loading}</p>
  if (data.unit_count === 0)
    return <p className="text-[13px] text-warning-text">{copy.audience.nobody}</p>
  const secs =
    data.sections.length && data.sections[0] !== 'All'
      ? `Sections ${data.sections.join(' and ')}`
      : ''
  return (
    <div className={cn('text-[13px] text-fg-muted', isFetching && 'opacity-70')} aria-live="polite">
      {copy.audience.result(data.combinations.length, data.headcount, data.estimated, secs)}
      {data.combinations.length > 0 && (
        <button
          type="button"
          className="ml-2 text-primary-text hover:underline"
          onClick={() => setOpen(!open)}
          aria-expanded={open}
        >
          {open ? copy.common.close : copy.readiness.showAll}
        </button>
      )}
      {open && <p className="mt-1 text-fg-subtle tabular">{data.combinations.join(', ')}</p>}
    </div>
  )
}

export function AudienceBuilder({
  termId,
  value,
  onChange,
  restrictTo,
  allowMultipleClasses = true,
}: {
  termId: number
  value: Audience | null
  onChange: (a: Audience | null) => void
  restrictTo?: Audience | null
  allowMultipleClasses?: boolean
}) {
  const cohorts = useCohorts(termId)
  const terms = value?.any ?? []
  const used = new Set(terms.map((t) => t.cohort))
  const options = (cohorts.data ?? [])
    .filter(
      (c) => !used.has(c.id) && (!restrictTo || restrictTo.any.some((t) => t.cohort === c.id)),
    )
    .map((c) => ({
      value: String(c.id),
      label: c.display_name,
      hint: copy.classes.students(c.strength),
    }))
  const update = (i: number, t: AudienceTerm) =>
    onChange({ any: terms.map((x, j) => (j === i ? t : x)) })
  const remove = (i: number) => {
    const next = terms.filter((_, j) => j !== i)
    onChange(next.length ? { any: next } : null)
  }
  return (
    <div className="flex flex-col gap-3">
      {terms.map((t, i) => (
        <TermEditor
          key={t.cohort}
          term={t}
          onChange={(nt) => update(i, nt)}
          onRemove={terms.length > 1 || !restrictTo ? () => remove(i) : undefined}
          restrict={restrictTo?.any.find((r) => r.cohort === t.cohort)}
        />
      ))}
      {(allowMultipleClasses || terms.length === 0) && options.length > 0 && (
        <div className="max-w-sm">
          <Combobox
            options={options}
            value={null}
            onChange={(v) => v && onChange({ any: [...terms, { cohort: Number(v) }] })}
            placeholder={terms.length ? copy.audience.combined : copy.audience.addClass}
            ariaLabel={copy.audience.addClass}
          />
        </div>
      )}
      <AudienceResult termId={termId} audience={value} />
    </div>
  )
}
