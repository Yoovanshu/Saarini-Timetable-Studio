/**
 * Sortable, selectable table (TanStack Table). Click a row to open it; tick rows for bulk
 * actions. Depends on: @tanstack/react-table, components/ui/checkbox.
 */
import {
  type ColumnDef,
  type RowData,
  createSortedRowModel,
  FlexRender,
  type RowSelectionState,
  rowSelectionFeature,
  rowSortingFeature,
  type SortingState,
  sortFns,
  tableFeatures,
  useTable,
} from '@tanstack/react-table'
import { ArrowDown, ArrowUp } from 'lucide-react'
import { useState } from 'react'

import { Checkbox } from '@/components/ui/checkbox'
import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

const features = tableFeatures({
  rowSortingFeature,
  rowSelectionFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns,
})

/** Column definition type for DataTable (TanStack Table v9 with sorting and selection). */
export type TableColumn<T extends RowData> = ColumnDef<typeof features, T, any> // eslint-disable-line @typescript-eslint/no-explicit-any

export function DataTable<T extends { id: number }>({
  data,
  columns,
  onRowClick,
  selection,
  onSelectionChange,
  rowLabel,
  dimRow,
  ariaLabel,
  selectAllLabel,
}: {
  data: T[]
  columns: TableColumn<T>[]
  onRowClick?: (row: T) => void
  selection?: RowSelectionState
  onSelectionChange?: (s: RowSelectionState) => void
  rowLabel: (row: T) => string
  dimRow?: (row: T) => boolean
  /** Names the table when a page shows several of them. */
  ariaLabel?: string
  /** Replaces "Select all" when a page shows several tables. */
  selectAllLabel?: string
}) {
  const [sorting, setSorting] = useState<SortingState>([])
  const selectable = !!onSelectionChange
  const table = useTable({
    features,
    data,
    columns,
    state: { sorting, rowSelection: selection ?? {} },
    getRowId: (r: T) => String(r.id),
    enableRowSelection: selectable,
    onSortingChange: setSorting,
    onRowSelectionChange: (
      updater: RowSelectionState | ((old: RowSelectionState) => RowSelectionState),
    ) => {
      if (!onSelectionChange) return
      onSelectionChange(typeof updater === 'function' ? updater(selection ?? {}) : updater)
    },
  })
  return (
    <div className="overflow-x-auto rounded-xl bg-surface">
      <table className="w-full text-sm" aria-label={ariaLabel}>
        <thead>
          {table.getHeaderGroups().map((hg) => (
            <tr key={hg.id} className="border-b border-border-strong text-left text-fg-muted">
              {selectable && (
                <th className="w-10 py-3 pl-4">
                  <Checkbox
                    aria-label={selectAllLabel ?? copy.list.selectAll}
                    checked={
                      table.getIsAllRowsSelected()
                        ? true
                        : table.getIsSomeRowsSelected()
                          ? 'indeterminate'
                          : false
                    }
                    onCheckedChange={(c) => table.toggleAllRowsSelected(c === true)}
                  />
                </th>
              )}
              {hg.headers.map((h) => {
                const sorted = h.column.getIsSorted()
                return (
                  <th
                    key={h.id}
                    className="px-4 py-3 font-medium whitespace-nowrap"
                    aria-sort={
                      sorted === 'asc' ? 'ascending' : sorted === 'desc' ? 'descending' : undefined
                    }
                  >
                    {h.column.getCanSort() ? (
                      <button
                        type="button"
                        className="inline-flex items-center gap-1 hover:text-fg"
                        onClick={h.column.getToggleSortingHandler()}
                      >
                        <FlexRender header={h} />
                        {sorted === 'asc' && <ArrowUp className="size-3.5" aria-hidden />}
                        {sorted === 'desc' && <ArrowDown className="size-3.5" aria-hidden />}
                      </button>
                    ) : (
                      <FlexRender header={h} />
                    )}
                  </th>
                )
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr
              key={row.id}
              className={cn(
                'border-b border-border last:border-b-0 transition-colors',
                onRowClick && 'cursor-pointer hover:bg-surface-2',
                row.getIsSelected() && 'bg-primary-tint',
                dimRow?.(row.original) && 'text-fg-subtle',
              )}
              onClick={() => onRowClick?.(row.original)}
            >
              {selectable && (
                <td className="py-[var(--row-pad-y)] pl-4" onClick={(e) => e.stopPropagation()}>
                  <Checkbox
                    aria-label={copy.list.selectRow(rowLabel(row.original))}
                    checked={row.getIsSelected()}
                    onCheckedChange={(c) => row.toggleSelected(c === true)}
                  />
                </td>
              )}
              {row.getAllCells().map((cell, i) => (
                <td key={cell.id} className="px-4 py-[var(--row-pad-y)]">
                  {i === 0 && onRowClick ? (
                    <button
                      type="button"
                      className="text-left hover:underline focus-visible:outline-2 focus-visible:outline-focus"
                      onClick={(e) => {
                        e.stopPropagation()
                        onRowClick(row.original)
                      }}
                    >
                      <FlexRender cell={cell} />
                    </button>
                  ) : (
                    <FlexRender cell={cell} />
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
