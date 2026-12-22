/** Friendly empty state: an icon, what this is, why it's empty, and one clear action. */
import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

export function EmptyState({
  icon: Icon,
  title,
  body,
  action,
}: {
  icon: LucideIcon
  title: string
  body?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
      <span className="grid size-14 place-items-center rounded-full bg-primary-tint text-primary-text">
        <Icon className="size-6" aria-hidden />
      </span>
      <h2 className="text-lg font-normal text-ink">{title}</h2>
      {body && <p className="max-w-md text-fg-muted">{body}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}
