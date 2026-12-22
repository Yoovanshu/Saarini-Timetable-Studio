/**
 * Wizard step 5: "How many halls?" makes Hall 1..N rows with building and seats, saved in one go.
 * Depends on: lib/api (POST /api/halls/bulk).
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { api, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

type Row = { name: string; building: string; capacity: string }

const blank = (n: number): Row => ({
  name: `Hall ${n}`,
  building: copy.setup.halls.defaultBuilding,
  capacity: '',
})

export function HallsQuickAdd({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient()
  const [count, setCount] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [showErrors, setShowErrors] = useState(false)
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/halls/bulk', {
          body: {
            halls: rows.map((r) => ({
              name: r.name.trim(),
              building_name: r.building.trim() || undefined,
              capacity: Number(r.capacity),
            })),
          },
        }),
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['halls'] })
      onDone()
    },
    onError: (err) => toast.error(errorMessage(err)),
  })

  const make = () => {
    const n = Math.max(0, Math.min(60, Number(count) || 0))
    setRows(Array.from({ length: n }, (_, i) => rows[i] ?? blank(i + 1)))
  }
  const set = (i: number, patch: Partial<Row>) =>
    setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  const capError = (r: Row) => !/^\d+$/.test(r.capacity.trim()) || Number(r.capacity) < 1
  const invalid = rows.some((r) => !r.name.trim() || capError(r))

  return (
    <div className="flex flex-col gap-5">
      <div className="flex items-end gap-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="hall-count">{copy.setup.halls.howMany}</Label>
          <Input
            id="hall-count"
            type="number"
            min={1}
            max={60}
            className="w-24"
            value={count}
            onChange={(e) => setCount(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                make()
              }
            }}
          />
        </div>
        <Button type="button" variant="tonal" onClick={make} disabled={!count}>
          {copy.setup.halls.makeRows}
        </Button>
      </div>

      {rows.length === 0 ? (
        <p className="text-fg-muted">{copy.setup.halls.noneYet}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full max-w-3xl text-sm tabular">
            <thead>
              <tr className="text-left text-fg-muted">
                <th className="py-2 pr-2 font-medium">{copy.setup.halls.name}</th>
                <th className="py-2 pr-2 font-medium">{copy.setup.halls.building}</th>
                <th className="py-2 pr-2 font-medium">{copy.setup.halls.capacity}</th>
                <th className="w-10" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  <td className="py-1 pr-2">
                    <Input
                      value={r.name}
                      aria-label={`${copy.setup.halls.name} ${i + 1}`}
                      aria-invalid={showErrors && !r.name.trim() ? true : undefined}
                      onChange={(e) => set(i, { name: e.target.value })}
                    />
                  </td>
                  <td className="py-1 pr-2">
                    <Input
                      value={r.building}
                      aria-label={`${copy.setup.halls.building} ${i + 1}`}
                      onChange={(e) => set(i, { building: e.target.value })}
                    />
                  </td>
                  <td className="py-1 pr-2">
                    <Input
                      className="w-24"
                      inputMode="numeric"
                      value={r.capacity}
                      aria-label={`${copy.setup.halls.capacity} ${i + 1}`}
                      aria-invalid={showErrors && capError(r) ? true : undefined}
                      onChange={(e) => set(i, { capacity: e.target.value })}
                    />
                  </td>
                  <td className="py-1">
                    <Button
                      type="button"
                      variant="subtle"
                      size="icon-sm"
                      aria-label={`${copy.common.remove} ${r.name}`}
                      onClick={() => setRows(rows.filter((_, j) => j !== i))}
                    >
                      <X />
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {showErrors && invalid && (
            <p role="alert" className="mt-2 text-[13px] text-clash-text">
              {copy.hallsQuick.fixRows}
            </p>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="ghost"
          onClick={() => setRows([...rows, blank(rows.length + 1)])}
        >
          <Plus />
          {copy.setup.halls.addRow}
        </Button>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          disabled={rows.length === 0 || save.isPending}
          onClick={() => {
            setShowErrors(true)
            if (!invalid) save.mutate()
          }}
        >
          {save.isPending ? copy.common.saving : copy.setup.saveAndContinue}
        </Button>
        <Button type="button" variant="subtle" onClick={onDone}>
          {copy.setup.halls.skip}
        </Button>
      </div>
    </div>
  )
}
