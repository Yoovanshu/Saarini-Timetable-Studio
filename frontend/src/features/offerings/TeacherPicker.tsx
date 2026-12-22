/** Pick one or more teachers (chips + searchable add, with "Create ..." inline). Empty = TBA. */
import { X } from 'lucide-react'
import { toast } from 'sonner'

import { Combobox } from '@/components/common/Combobox'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useSaveTeacher, useTeachers } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

export function TeacherPicker({
  value,
  onChange,
  label,
}: {
  value: number[]
  onChange: (ids: number[]) => void
  label: string
}) {
  const teachers = useTeachers()
  const save = useSaveTeacher()
  const byId = new Map((teachers.data ?? []).map((t) => [t.id, t]))
  const options = (teachers.data ?? [])
    .filter((t) => t.is_active && !value.includes(t.id))
    .map((t) => ({ value: String(t.id), label: t.display_name, hint: t.short_name }))
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={label}>
      {value.length === 0 && <Badge variant="warning">{copy.offerings.tba}</Badge>}
      {value.map((id) => (
        <span
          key={id}
          className="inline-flex h-7 items-center gap-1 rounded-sm bg-selected pr-1 pl-2.5 text-[13px] text-selected-fg"
        >
          {byId.get(id)?.display_name ?? id}
          <Button
            type="button"
            variant="subtle"
            size="icon-xs"
            className="text-selected-fg"
            aria-label={`${copy.common.remove} ${byId.get(id)?.display_name ?? ''}`}
            onClick={() => onChange(value.filter((x) => x !== id))}
          >
            <X />
          </Button>
        </span>
      ))}
      <div className="w-52">
        <Combobox
          options={options}
          value={null}
          placeholder={copy.offerings.addTeacher}
          ariaLabel={`${label}: ${copy.offerings.addTeacher}`}
          onChange={(v) => v && onChange([...value, Number(v)])}
          onCreate={(name) =>
            save.mutate(
              { body: { full_name: name } },
              {
                onSuccess: (t) => onChange([...value, (t as { id: number }).id]),
                onError: (e) => toast.error(errorMessage(e)),
              },
            )
          }
        />
      </div>
    </div>
  )
}
