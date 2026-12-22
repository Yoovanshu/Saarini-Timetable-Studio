/** A short, dismissible first-time tip. Remembered per browser; never blocks anything. */
import { Lightbulb, X } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { copy } from '@/lib/copy'
import { safeStorage } from '@/lib/storage'

export function TipCard({ id, children }: { id: string; children: React.ReactNode }) {
  const key = `saarini.tip.${id}`
  const [hidden, setHidden] = useState(safeStorage.get(key) === '1')
  if (hidden) return null
  return (
    <aside
      aria-label={copy.common.tip}
      className="flex items-start gap-3 rounded-xl bg-primary-tint px-4 py-3 text-primary-text"
    >
      <Lightbulb className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="flex-1 text-[13px]">{children}</div>
      <Button
        variant="subtle"
        size="icon-xs"
        aria-label={copy.common.dismissTip}
        onClick={() => {
          safeStorage.set(key, '1')
          setHidden(true)
        }}
      >
        <X />
      </Button>
    </aside>
  )
}
