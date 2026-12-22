/** Edit a short list of text lines (header lines, signatory lines): add, remove, reorder. */
import { ArrowDown, ArrowUp, Plus, X } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { copy } from '@/lib/copy'

export function LinesEditor({
  value,
  onChange,
  max = 6,
  addLabel,
  ariaLabel,
}: {
  value: string[]
  onChange: (lines: string[]) => void
  max?: number
  addLabel: string
  ariaLabel: string
}) {
  const set = (i: number, v: string) => onChange(value.map((line, j) => (j === i ? v : line)))
  const move = (i: number, d: number) => {
    const next = [...value]
    ;[next[i], next[i + d]] = [next[i + d], next[i]]
    onChange(next)
  }
  return (
    <div className="flex flex-col gap-2" role="group" aria-label={ariaLabel}>
      {value.map((line, i) => (
        <div key={i} className="flex items-center gap-1">
          <Input
            value={line}
            onChange={(e) => set(i, e.target.value)}
            aria-label={`${ariaLabel} ${i + 1}`}
          />
          <Button
            type="button"
            variant="subtle"
            size="icon-sm"
            aria-label={copy.common.moveUp}
            disabled={i === 0}
            onClick={() => move(i, -1)}
          >
            <ArrowUp />
          </Button>
          <Button
            type="button"
            variant="subtle"
            size="icon-sm"
            aria-label={copy.common.moveDown}
            disabled={i === value.length - 1}
            onClick={() => move(i, 1)}
          >
            <ArrowDown />
          </Button>
          <Button
            type="button"
            variant="subtle"
            size="icon-sm"
            aria-label={copy.common.remove}
            onClick={() => onChange(value.filter((_, j) => j !== i))}
          >
            <X />
          </Button>
        </div>
      ))}
      {value.length < max && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="self-start"
          onClick={() => onChange([...value, ''])}
        >
          <Plus />
          {addLabel}
        </Button>
      )}
    </div>
  )
}
