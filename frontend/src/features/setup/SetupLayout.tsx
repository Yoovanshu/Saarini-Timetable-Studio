/** Centered layout for first-run setup. */
import type { ReactNode } from 'react'

import { Wordmark } from '@/components/common/Wordmark'
import { cn } from '@/lib/utils'

export function SetupLayout({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className="flex min-h-screen flex-col items-center bg-bg px-4 py-10">
      <div className="mb-8">
        <Wordmark size="lg" />
      </div>
      <main className={cn('w-full rounded-2xl bg-surface p-8', wide ? 'max-w-5xl' : 'max-w-md')}>
        {children}
      </main>
    </div>
  )
}
