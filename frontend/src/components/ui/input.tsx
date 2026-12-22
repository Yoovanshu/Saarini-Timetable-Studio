/** Text input: 8px corners, a 3:1 border, primary focus ring. Depends on: lib/utils.cn. */
import * as React from 'react'

import { cn } from '@/lib/utils'

function Input({ className, type, ...props }: React.ComponentProps<'input'>) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        'h-9 w-full min-w-0 rounded-md border border-input bg-surface px-3 py-1 text-sm text-fg transition-[border-color,box-shadow] duration-150 outline-none placeholder:text-fg-subtle file:inline-flex file:h-6 file:border-0 file:bg-transparent file:text-sm file:font-medium focus-visible:border-primary focus-visible:shadow-[0_0_0_1px_var(--primary)] focus-visible:outline-none disabled:cursor-not-allowed disabled:bg-surface-2 disabled:text-fg-subtle aria-invalid:border-clash aria-invalid:shadow-[0_0_0_1px_var(--clash)] tabular',
        className,
      )}
      {...props}
    />
  )
}

export { Input }
