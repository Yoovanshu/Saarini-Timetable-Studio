/**
 * Top bar: term switcher, search (opens the command palette).
 * Depends on: lib/term-store, components/ui select.
 */
import { Search } from 'lucide-react'

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { copy } from '@/lib/copy'
import { useCurrentTerm, useTermStore } from '@/lib/term-store'

export function TopBar({ onSearch }: { onSearch: () => void }) {
  const { term, terms } = useCurrentTerm()
  const setTermId = useTermStore((s) => s.setTermId)
  const isMac = typeof navigator !== 'undefined' && /Mac/i.test(navigator.platform)

  return (
    <header className="sticky top-0 z-30 flex h-16 items-center gap-3 bg-bg px-6">
      <Select
        value={term ? String(term.id) : undefined}
        onValueChange={(v) => setTermId(Number(v))}
        disabled={terms.length === 0}
      >
        <SelectTrigger
          aria-label={copy.topbar.term}
          className="h-10 min-w-56 rounded-full border-border-strong bg-surface"
        >
          <SelectValue placeholder={copy.topbar.noTerm} />
        </SelectTrigger>
        <SelectContent>
          {terms.map((t) => (
            <SelectItem key={t.id} value={String(t.id)}>
              {t.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      <button
        type="button"
        onClick={onSearch}
        className="flex h-10 min-w-0 max-w-xl flex-1 items-center gap-3 rounded-full bg-surface-3 px-4 text-left text-fg-subtle transition-colors hover:bg-[color-mix(in_oklch,var(--surface-3),var(--text)_5%)]"
      >
        <Search className="size-[18px]" aria-hidden />
        <span className="min-w-0 flex-1 truncate">{copy.topbar.searchHint}</span>
        <kbd className="shrink-0 rounded-sm border border-border-strong bg-surface px-1.5 text-xs text-fg-muted">
          {isMac ? '⌘ K' : 'Ctrl K'}
        </kbd>
      </button>

      <div className="flex-1" />
    </header>
  )
}
