/**
 * Rule sentence builder (spec 11.4): [Who] [must / should, with importance] [rule] [details],
 * all dropdowns and chips, e.g. "DMBA-BA Sem III must have classes only between P1 and P6 on
 * all days". The server writes the final sentence and checks the details.
 * Depends on: features/rules/api, master/api, classes/api, settings time grid, components.
 */
import { X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ChipToggleGroup } from '@/components/common/ChipToggleGroup'
import { Combobox } from '@/components/common/Combobox'
import { Field } from '@/components/common/Field'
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useCohorts } from '@/features/classes/api'
import { useBuildings, useCourses, useHalls, useProgrammes } from '@/features/master/api'
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'

import { type Rule, type RuleIn, useRuleMutations, useRuleTypes } from './api'
import { defaultParams, type RuleDraft, strengthForType, strengthsFor } from './draft'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

function MultiPick({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: { value: string; label: string }[]
  value: number[]
  onChange: (v: number[]) => void
}) {
  const byId = new Map(options.map((o) => [Number(o.value), o.label]))
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap gap-1.5">
        {value.map((id) => (
          <span
            key={id}
            className="flex h-7 items-center gap-1 rounded-full bg-selected pr-1 pl-3 text-xs font-medium text-selected-fg"
          >
            {byId.get(id) ?? id}
            <button
              type="button"
              aria-label={`${copy.common.remove} ${byId.get(id) ?? id}`}
              className="grid size-5 place-items-center rounded-full hover:bg-surface/60"
              onClick={() => onChange(value.filter((x) => x !== id))}
            >
              <X className="size-3" aria-hidden />
            </button>
          </span>
        ))}
      </div>
      <Combobox
        ariaLabel={label}
        placeholder={copy.rules.pickWho}
        options={options.filter((o) => !value.includes(Number(o.value)))}
        value={null}
        onChange={(v) => v && onChange([...value, Number(v)])}
      />
    </div>
  )
}

export function RuleEditor({
  open,
  onOpenChange,
  rule,
  initial,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  rule: Rule | null
  initial: RuleDraft
}) {
  const { term } = useCurrentTerm()
  const types = useRuleTypes()
  const programmes = useProgrammes()
  const cohorts = useCohorts(term?.id)
  const courses = useCourses()
  const buildings = useBuildings()
  const halls = useHalls()
  const tmpl = useTimeTemplate(term?.id)
  const m = useRuleMutations(term?.id)
  const [d, setD] = useState<RuleDraft>(initial)
  const set = (patch: Partial<RuleDraft>) => setD((x) => ({ ...x, ...patch }))
  const setParam = (k: string, v: unknown) =>
    setD((x) => ({ ...x, params: { ...x.params, [k]: v } }))
  const type = (types.data ?? []).find((t) => t.key === d.type)
  const periods = (tmpl.data?.periods ?? []) as { index: number; label: string; start: string }[]
  const days = term?.teaching_days ?? [0, 1, 2, 3, 4]

  const options: Record<string, { value: string; label: string }[]> = {
    programme: (programmes.data ?? []).map((p) => ({
      value: String(p.id),
      label: p.code || p.name,
    })),
    class: (cohorts.data ?? []).map((c) => ({ value: String(c.id), label: c.display_name })),
    section: (cohorts.data ?? []).flatMap((c) =>
      c.sections
        .filter((s) => !s.is_hidden)
        .map((s) => ({ value: String(s.id), label: `${c.display_name} Section ${s.name}` })),
    ),
    course: (courses.data ?? []).map((c) => ({
      value: String(c.id),
      label: c.code ? `${c.code} ${c.name}` : c.name,
    })),
  }

  const changeType = (key: string) => {
    const t = (types.data ?? []).find((x) => x.key === key)
    const kind = t && !t.scopes.includes(d.kind) ? t.scopes[0] : d.kind
    set({
      type: key,
      kind,
      ids: kind === d.kind ? d.ids : [],
      strength: strengthForType(key, t?.default_strength ?? d.strength),
      params: defaultParams(key),
    })
  }

  const periodSelect = (key: 'earliest' | 'latest', label: string) => (
    <Field label={label}>
      <Select
        value={d.params[key] != null ? String(d.params[key]) : undefined}
        onValueChange={(v) => setParam(key, Number(v))}
      >
        <SelectTrigger className="w-36">
          <SelectValue placeholder="—" />
        </SelectTrigger>
        <SelectContent>
          {periods.map((p) => (
            <SelectItem key={p.index} value={String(p.index)}>
              {p.label} ({p.start})
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  )

  const daysPicker = (
    <div className="flex flex-col gap-1.5">
      <span className="text-[13px] font-medium">{copy.rules.onDays}</span>
      <ChipToggleGroup
        ariaLabel={copy.rules.onDays}
        options={days.map((x) => ({ value: String(x), label: DAYS[x] }))}
        value={((d.params.days as number[] | undefined) ?? []).map(String)}
        onChange={(v) => setParam('days', v.length ? v.map(Number) : null)}
      />
      <span className="text-xs text-fg-subtle">{copy.rules.daysHelp}</span>
    </div>
  )

  const submit = () => {
    const body: RuleIn = {
      type: d.type,
      scope: {
        kind: d.kind as NonNullable<RuleIn['scope']>['kind'],
        ids: d.kind === 'everyone' ? [] : d.ids,
      },
      params: d.params,
      strength: strengthForType(d.type, d.strength) as RuleIn['strength'],
      note: d.note,
      is_enabled: rule?.is_enabled ?? true,
    }
    m.save.mutate(
      { id: rule?.id, rev: rule?.rev, body },
      {
        onSuccess: () => {
          toast.success(copy.rules.saved)
          onOpenChange(false)
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{rule ? copy.rules.edit : copy.rules.add}</DialogTitle>
          <DialogDescription>{copy.rules.intro}</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          <Field label={copy.rules.what}>
            <Select value={d.type} onValueChange={changeType}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(types.data ?? []).map((t) => (
                  <SelectItem key={t.key} value={t.key}>
                    {copy.rules.types[t.key] ?? t.key}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={copy.rules.who}>
              <Select value={d.kind} onValueChange={(kind) => set({ kind, ids: [] })}>
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {(type?.scopes ?? ['everyone']).map((k) => (
                    <SelectItem key={k} value={k}>
                      {copy.rules.whoKinds[k] ?? k}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field label={copy.rules.how}>
              <Select
                value={strengthForType(d.type, d.strength)}
                onValueChange={(strength) => set({ strength })}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {strengthsFor(d.type).map((s) => (
                    <SelectItem key={s} value={s}>
                      {copy.rules.strengths[s]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          </div>
          {d.kind !== 'everyone' && options[d.kind] && (
            <MultiPick
              label={copy.rules.whoKinds[d.kind] ?? d.kind}
              options={options[d.kind]}
              value={d.ids}
              onChange={(ids) => set({ ids })}
            />
          )}
          {d.type === 'time_window' && (
            <>
              <div className="flex flex-wrap gap-3">
                {periodSelect('earliest', copy.rules.from)}
                {periodSelect('latest', copy.rules.to)}
              </div>
              {daysPicker}
            </>
          )}
          {(d.type === 'free_period' || d.type === 'avoid_periods') && (
            <>
              <div className="flex flex-col gap-1.5">
                <span className="text-[13px] font-medium">{copy.rules.periods}</span>
                <ChipToggleGroup
                  ariaLabel={copy.rules.periods}
                  options={periods.map((p) => ({ value: String(p.index), label: p.label }))}
                  value={((d.params.periods as number[] | undefined) ?? []).map(String)}
                  onChange={(v) => setParam('periods', v.map(Number))}
                />
              </div>
              {daysPicker}
            </>
          )}
          {(d.type === 'max_periods_day' || d.type === 'max_consecutive') && (
            <Field label={copy.rules.number}>
              <Select
                value={d.params.n != null ? String(d.params.n) : undefined}
                onValueChange={(v) => setParam('n', Number(v))}
              >
                <SelectTrigger className="w-28">
                  <SelectValue placeholder="—" />
                </SelectTrigger>
                <SelectContent>
                  {periods.map((p, i) => (
                    <SelectItem key={p.index} value={String(i + 1)}>
                      {i + 1}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          )}
          {d.type === 'balance_days' && (
            <Field label={copy.rules.minPerDay} help={copy.rules.minPerDayHelp}>
              <Select
                value={String(d.params.min ?? 4)}
                onValueChange={(v) => setParam('min', Number(v))}
              >
                <SelectTrigger className="w-28">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
                    <SelectItem key={n} value={String(n)}>
                      {n}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          )}
          {d.type === 'home_building' && (
            <Field label={copy.rules.building}>
              <Select
                value={d.params.building_id != null ? String(d.params.building_id) : undefined}
                onValueChange={(v) => setParam('building_id', Number(v))}
              >
                <SelectTrigger className="w-60">
                  <SelectValue placeholder="—" />
                </SelectTrigger>
                <SelectContent>
                  {(buildings.data ?? []).map((b) => (
                    <SelectItem key={b.id} value={String(b.id)}>
                      {b.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          )}
          {d.type === 'preferred_halls' && (
            <div className="flex flex-col gap-1.5">
              <span className="text-[13px] font-medium">{copy.rules.halls}</span>
              <MultiPick
                label={copy.rules.halls}
                options={(halls.data ?? [])
                  .filter((h) => h.is_active)
                  .map((h) => ({ value: String(h.id), label: h.name }))}
                value={(d.params.hall_ids as number[] | undefined) ?? []}
                onChange={(v) => setParam('hall_ids', v)}
              />
            </div>
          )}
          <Field label={copy.rules.note}>
            <Input value={d.note} maxLength={240} onChange={(e) => set({ note: e.target.value })} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="subtle" onClick={() => onOpenChange(false)}>
            {copy.common.cancel}
          </Button>
          <Button disabled={m.save.isPending} onClick={submit}>
            {copy.rules.save}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
