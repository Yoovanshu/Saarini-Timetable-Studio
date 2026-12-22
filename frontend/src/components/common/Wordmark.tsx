/** The Saarini wordmark: Latin name plus सारिणी. */
import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

export function Wordmark({ size = 'md', className }: { size?: 'md' | 'lg'; className?: string }) {
  return (
    <span className={cn('inline-flex items-baseline gap-2 select-none', className)}>
      <span className={cn('font-medium text-ink', size === 'lg' ? 'text-3xl' : 'text-xl')}>
        {copy.app.name}
      </span>
      <span
        lang="hi"
        className={cn('font-medium text-primary-text', size === 'lg' ? 'text-2xl' : 'text-base')}
      >
        {copy.app.nameHindi}
      </span>
    </span>
  )
}
