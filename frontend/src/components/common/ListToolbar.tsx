/** Search box, "show switched-off" toggle and page actions above a list. */
import { Search } from 'lucide-react'
import type { ReactNode } from 'react'

import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { copy } from '@/lib/copy'

export function ListToolbar({
  query,
  onQuery,
  showInactive,
  onShowInactive,
  children,
}: {
  query: string
  onQuery: (q: string) => void
  showInactive?: boolean
  onShowInactive?: (v: boolean) => void
  children?: ReactNode
}) {
  return (
    <div className="mb-4 flex flex-wrap items-center gap-3">
      <div className="relative w-full max-w-sm">
        <Search
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-subtle"
          aria-hidden
        />
        <Input
          type="search"
          value={query}
          onChange={(e) => onQuery(e.target.value)}
          placeholder={copy.list.search}
          aria-label={copy.list.search}
          className="rounded-full pl-9"
        />
      </div>
      {onShowInactive && (
        <div className="flex items-center gap-2">
          <Switch id="show-inactive" checked={!!showInactive} onCheckedChange={onShowInactive} />
          <Label htmlFor="show-inactive" className="font-normal text-fg-muted">
            {copy.list.showInactive}
          </Label>
        </div>
      )}
      <div className="flex-1" />
      {children}
    </div>
  )
}
