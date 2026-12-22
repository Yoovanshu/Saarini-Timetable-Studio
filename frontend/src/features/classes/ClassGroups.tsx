/** Group sets (practical groups, tutorial groups, tracks...) and their groups. */
import { Plus, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Button } from '@/components/ui/button'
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

import { type CohortDetail, type GroupSet, useCohortMutations, useGroupSetMutations } from './api'

type GRow = { id?: number; name: string; section_id: number | null; strength: string }

function SetEditor({ set, cohort }: { set: GroupSet; cohort: CohortDetail }) {
  const m = useGroupSetMutations()
  const sections = cohort.sections.filter((s) => !s.is_hidden)
  const [rows, setRows] = useState<GRow[]>(
    set.groups.map((g) => ({
      id: g.id,
      name: g.name,
      section_id: g.section_id,
      strength: g.strength == null ? '' : String(g.strength),
    })),
  )
  const [confirm, setConfirm] = useState(false)
  const perSection = set.scope === 'per_section'
  const fail = (e: unknown) => toast.error(errorMessage(e))
  return (
    <section className="rounded-lg border border-border p-4" aria-label={set.name}>
      <div className="mb-3 flex items-center gap-2">
        <h3 className="flex-1 font-medium text-ink">{set.name}</h3>
        <span className="text-[13px] text-fg-subtle">
          {copy.classes.kinds[set.kind]}, {copy.classes.scopes[set.scope].toLowerCase()}
        </span>
        <Button
          variant="subtle"
          size="icon-sm"
          aria-label={copy.classes.deleteSet}
          onClick={() => setConfirm(true)}
        >
          <Trash2 />
        </Button>
      </div>
      <fieldset className="flex flex-col gap-2">
        {rows.map((r, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2">
            {perSection && (
              <Select
                value={r.section_id ? String(r.section_id) : ''}
                onValueChange={(v) =>
                  setRows(rows.map((x, j) => (j === i ? { ...x, section_id: Number(v) } : x)))
                }
              >
                <SelectTrigger className="w-28" aria-label={`${copy.classes.sectionName} ${i + 1}`}>
                  <SelectValue placeholder={copy.classes.sectionName} />
                </SelectTrigger>
                <SelectContent>
                  {(sections.length ? sections : cohort.sections).map((s) => (
                    <SelectItem key={s.id} value={String(s.id)}>
                      {s.is_hidden ? copy.audience.allSections : s.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            <Input
              className="w-40"
              value={r.name}
              aria-label={`${copy.classes.groupName} ${i + 1}`}
              onChange={(e) =>
                setRows(rows.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))
              }
            />
            <Input
              className="w-24 tabular"
              inputMode="numeric"
              value={r.strength}
              placeholder="—"
              title={copy.classes.groupStrengthHelp}
              aria-label={`${copy.classes.groupStrength} ${i + 1}`}
              onChange={(e) =>
                setRows(rows.map((x, j) => (j === i ? { ...x, strength: e.target.value } : x)))
              }
            />
            <Button
              type="button"
              variant="subtle"
              size="icon-sm"
              aria-label={`${copy.common.remove} ${r.name}`}
              onClick={() => setRows(rows.filter((_, j) => j !== i))}
            >
              <X />
            </Button>
          </div>
        ))}
        <div className="flex gap-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() =>
              setRows([
                ...rows,
                {
                  name: `G${rows.length + 1}`,
                  section_id: perSection
                    ? (sections[0]?.id ?? cohort.sections[0]?.id ?? null)
                    : null,
                  strength: '',
                },
              ])
            }
          >
            <Plus />
            {copy.classes.addGroup}
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={
              m.groups.isPending ||
              rows.some((r) => !r.name.trim() || (r.strength && !/^\d+$/.test(r.strength)))
            }
            onClick={() =>
              m.groups.mutate(
                {
                  id: set.id,
                  body: {
                    groups: rows.map((r) => ({
                      id: r.id ?? null,
                      name: r.name.trim(),
                      section_id: r.section_id,
                      strength: r.strength ? Number(r.strength) : null,
                      electives: [],
                    })),
                  },
                },
                { onSuccess: () => toast.success(copy.common.saved), onError: fail },
              )
            }
          >
            {copy.common.save}
          </Button>
        </div>
      </fieldset>
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={copy.list.deleteTitle(set.name)}
        body={copy.list.deleteBody}
        actionLabel={copy.common.delete}
        destructive
        onConfirm={() =>
          m.remove.mutate(set.id, { onSuccess: () => setConfirm(false), onError: fail })
        }
      />
    </section>
  )
}

export function ClassGroups({ cohort }: { cohort: CohortDetail }) {
  const m = useCohortMutations(cohort.id)
  const [name, setName] = useState('')
  const [kind, setKind] = useState<
    'practical' | 'tutorial' | 'elective_basket' | 'track' | 'other'
  >('practical')
  const [scope, setScope] = useState<'per_section' | 'whole_class'>('whole_class')
  const sets = cohort.group_sets.filter((g) => !['combinations', 'local_split'].includes(g.kind))
  return (
    <div className="flex flex-col gap-4">
      <p className="text-fg-muted">{copy.classes.groupsIntro}</p>
      {sets.map((s) => (
        <SetEditor key={`${s.id}-${s.rev}`} set={s} cohort={cohort} />
      ))}
      <form
        className="flex flex-wrap items-end gap-2 rounded-lg bg-surface-2 p-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (!name.trim()) return
          m.addGroupSet.mutate(
            { name: name.trim(), kind, scope, applies_to: null },
            { onSuccess: () => setName(''), onError: (er) => toast.error(errorMessage(er)) },
          )
        }}
      >
        <Input
          className="w-56"
          placeholder={copy.classes.groupSetName}
          aria-label={copy.classes.groupSetName}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Select value={kind} onValueChange={(v) => setKind(v as typeof kind)}>
          <SelectTrigger className="w-48" aria-label={copy.classes.groupSetKind}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {(['practical', 'tutorial', 'elective_basket', 'track', 'other'] as const).map((k) => (
              <SelectItem key={k} value={k}>
                {copy.classes.kinds[k]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={scope} onValueChange={(v) => setScope(v as typeof scope)}>
          <SelectTrigger className="w-52" aria-label={copy.classes.groupSetScope}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {(['whole_class', 'per_section'] as const).map((k) => (
              <SelectItem key={k} value={k}>
                {copy.classes.scopes[k]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button type="submit" variant="tonal" disabled={!name.trim()}>
          <Plus />
          {copy.classes.addGroupSet}
        </Button>
      </form>
    </div>
  )
}
