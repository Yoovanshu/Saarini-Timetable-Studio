/** Multi-line text input matching Input. Depends on: lib/utils.cn. */
import * as React from 'react'

import { cn } from '@/lib/utils'

function Textarea({ className, ...props }: React.ComponentProps<'textarea'>) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        'flex field-sizing-content min-h-20 w-full rounded-md border border-input bg-surface px-3 py-2 text-sm text-fg transition-[border-color,box-shadow] duration-150 outline-none placeholder:text-fg-subtle focus-visible:border-primary focus-visible:shadow-[0_0_0_1px_var(--primary)] focus-visible:outline-none disabled:cursor-not-allowed disabled:bg-surface-2 aria-invalid:border-clash',
        className,
      )}
      {...props}
    />
  )
}

export { Textarea }
