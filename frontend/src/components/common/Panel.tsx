/** A white surface on the tonal page background (Material card). */
import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

export function Panel({
  title,
  description,
  actions,
  children,
  className,
  bodyClassName,
}: {
  title?: string
  description?: ReactNode
  actions?: ReactNode
  children: ReactNode
  className?: string
  bodyClassName?: string
}) {
  return (
    <section className={cn('rounded-xl bg-surface', className)}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 px-6 pt-5">
          <div className="min-w-0">
            {title && <h2 className="text-lg font-normal text-ink">{title}</h2>}
            {description && <p className="mt-0.5 max-w-3xl text-fg-muted">{description}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cn('px-6 pt-4 pb-6', bodyClassName)}>{children}</div>
    </section>
  )
}
