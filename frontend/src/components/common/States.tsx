/** Loading and error blocks used while data loads or when a request fails. */
import { AlertCircle, Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

export function Loading({ label = copy.common.loading }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 px-2 py-10 text-fg-muted">
      <Loader2 className="size-4 animate-spin" aria-hidden />
      {label}
    </div>
  )
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-3 rounded-lg bg-clash-tint px-4 py-3 text-clash-text"
    >
      <AlertCircle className="size-4" aria-hidden />
      <span className="flex-1">{errorMessage(error)}</span>
      {onRetry && (
        <Button size="sm" variant="outline" onClick={onRetry}>
          {copy.common.retry}
        </Button>
      )}
    </div>
  )
}
