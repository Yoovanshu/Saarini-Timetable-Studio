/**
 * Settings > Lists: edit the dropdown lists (hall sizes, designations, course types, parts of a
 * course, hall features, titles). Each list is saved as a whole.
 * Depends on: lib/api (GET/PUT /api/lookups/{kind}).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, Plus, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { Panel } from '@/components/common/Panel'
import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { api, type Schemas, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

type Item = Schemas['LookupItem-Output']
const KINDS = Object.keys(copy.lookups.kinds)

export function useLookup(kind: string) {
  return useQuery({
    queryKey: ['lookup', kind],
    queryFn: () => unwrap(api.GET('/api/lookups/{kind}', { params: { path: { kind } } })),
  })
}

function ListEditor({ kind }: { kind: string }) {
  const qc = useQueryClient()
  const { data, isLoading, error, refetch } = useLookup(kind)
  const [items, setItems] = useState<Item[]>([])
  useEffect(() => {
    if (data) setItems(data)
  }, [data])
  const save = useMutation({
    mutationFn: () =>
      unwrap(api.PUT('/api/lookups/{kind}', { params: { path: { kind } }, body: { items } })),
    onSuccess: (rows) => {
      qc.setQueryData(['lookup', kind], rows)
      void qc.invalidateQueries({ queryKey: ['halls'] })
      toast.success(copy.lookups.saved)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />

  const set = (i: number, patch: Partial<Item>) =>
    setItems(items.map((it, j) => (j === i ? { ...it, ...patch } : it)))
  const setData = (i: number, key: string, value: unknown) =>
    set(i, { data: { ...(items[i].data ?? {}), [key]: value } })
  const move = (i: number, d: number) => {
    const next = [...items]
    ;[next[i], next[i + d]] = [next[i + d], next[i]]
    setItems(next)
  }
  const blankLabel = items.some((it) => !it.label.trim())

  return (
    <div className="flex flex-col gap-4">
      <p className="max-w-3xl text-fg-muted">{copy.lookups.kindHelp[kind]}</p>
      <table className="w-full max-w-3xl text-sm tabular">
        <thead>
          <tr className="text-left text-fg-muted">
            <th className="py-2 pr-2 font-medium">{copy.lookups.label}</th>
            {kind === 'size_class' && (
              <th className="py-2 pr-2 font-medium">{copy.lookups.minSeats}</th>
            )}
            {kind === 'designation' && (
              <>
                <th className="py-2 pr-2 font-medium">{copy.lookups.priority}</th>
                <th className="py-2 pr-2 font-medium">{copy.lookups.weeklyLoad}</th>
              </>
            )}
            {kind === 'component_type' && (
              <th className="py-2 pr-2 font-medium">{copy.lookups.short}</th>
            )}
            <th className="w-28" />
          </tr>
        </thead>
        <tbody>
          {items.map((it, i) => (
            <tr key={it.id ?? `new-${i}`}>
              <td className="py-1 pr-2">
                <Input
                  value={it.label}
                  aria-label={`${copy.lookups.label} ${i + 1}`}
                  aria-invalid={!it.label.trim() ? true : undefined}
                  onChange={(e) => set(i, { label: e.target.value })}
                />
              </td>
              {kind === 'size_class' && (
                <td className="py-1 pr-2">
                  <Input
                    type="number"
                    min={0}
                    className="w-28"
                    aria-label={`${copy.lookups.minSeats} ${i + 1}`}
                    value={Number(it.data?.min_capacity ?? 0)}
                    onChange={(e) =>
                      setData(i, 'min_capacity', Math.max(0, Math.round(Number(e.target.value))))
                    }
                  />
                </td>
              )}
              {kind === 'designation' && (
                <>
                  <td className="py-1 pr-2">
                    <Select
                      value={String(it.data?.priority ?? 'normal')}
                      onValueChange={(v) => setData(i, 'priority', v)}
                    >
                      <SelectTrigger
                        className="w-32"
                        aria-label={`${copy.lookups.priority} ${i + 1}`}
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {Object.entries(copy.lookups.priorities).map(([k, l]) => (
                          <SelectItem key={k} value={k}>
                            {l}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </td>
                  <td className="py-1 pr-2">
                    <Input
                      type="number"
                      min={0}
                      className="w-24"
                      title={copy.lookups.weeklyLoadHelp}
                      aria-label={`${copy.lookups.weeklyLoad} ${i + 1}`}
                      value={it.data?.weekly_load == null ? '' : Number(it.data.weekly_load)}
                      onChange={(e) =>
                        setData(
                          i,
                          'weekly_load',
                          e.target.value === ''
                            ? null
                            : Math.max(0, Math.round(Number(e.target.value))),
                        )
                      }
                    />
                  </td>
                </>
              )}
              {kind === 'component_type' && (
                <td className="py-1 pr-2">
                  <Input
                    className="w-16"
                    maxLength={3}
                    aria-label={`${copy.lookups.short} ${i + 1}`}
                    value={String(it.data?.short ?? '')}
                    onChange={(e) => setData(i, 'short', e.target.value)}
                  />
                </td>
              )}
              <td className="py-1">
                <div className="flex">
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
                    disabled={i === items.length - 1}
                    onClick={() => move(i, 1)}
                  >
                    <ArrowDown />
                  </Button>
                  <Button
                    type="button"
                    variant="subtle"
                    size="icon-sm"
                    aria-label={`${copy.common.remove} ${it.label}`}
                    onClick={() => setItems(items.filter((_, j) => j !== i))}
                  >
                    <X />
                  </Button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="ghost"
          onClick={() =>
            setItems([
              ...items,
              {
                id: null,
                label: '',
                key: '',
                sort_order: items.length,
                is_active: true,
                data: kind === 'size_class' ? { min_capacity: 0 } : {},
              },
            ])
          }
        >
          <Plus />
          {copy.lookups.addItem}
        </Button>
        <Button type="button" disabled={save.isPending || blankLabel} onClick={() => save.mutate()}>
          {save.isPending ? copy.common.saving : copy.common.save}
        </Button>
      </div>
    </div>
  )
}

export function ListsSettings() {
  const [kind, setKind] = useState(KINDS[0])
  return (
    <Panel title={copy.lookups.title} description={copy.lookups.intro}>
      <Tabs value={kind} onValueChange={setKind}>
        <TabsList className="flex h-auto flex-wrap justify-start gap-1 bg-transparent p-0">
          {KINDS.map((k) => (
            <TabsTrigger
              key={k}
              value={k}
              className="h-8 flex-none rounded-full border border-input px-3 data-[state=active]:border-transparent data-[state=active]:bg-selected data-[state=active]:text-selected-fg"
            >
              {copy.lookups.kinds[k]}
            </TabsTrigger>
          ))}
        </TabsList>
        {KINDS.map((k) => (
          <TabsContent key={k} value={k} className="mt-5">
            {k === kind && <ListEditor kind={k} />}
          </TabsContent>
        ))}
      </Tabs>
    </Panel>
  )
}
