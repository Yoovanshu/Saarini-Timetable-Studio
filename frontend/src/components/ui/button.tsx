/**
 * Button (Material 3 style): pill shape, filled / tonal / outlined / text variants.
 * Depends on: radix-ui Slot, class-variance-authority, lib/utils.cn. Colours from tokens only.
 */
import * as React from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { Slot } from 'radix-ui'

import { cn } from '@/lib/utils'

const buttonVariants = cva(
  'group/button inline-flex shrink-0 items-center justify-center gap-2 rounded-full border border-transparent text-sm font-medium whitespace-nowrap transition-[background-color,border-color,box-shadow,color] duration-150 ease-(--ease-standard) outline-none select-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:pointer-events-none disabled:opacity-45 aria-invalid:border-clash [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*="size-"])]:size-4',
  {
    variants: {
      variant: {
        default: 'bg-primary text-primary-foreground hover:bg-primary-hover hover:shadow-1',
        tonal:
          'bg-selected text-selected-fg hover:shadow-1 hover:bg-[color-mix(in_oklch,var(--selected),var(--selected-fg)_8%)]',
        outline:
          'border-input bg-surface text-primary-text hover:bg-primary-tint aria-expanded:bg-primary-tint',
        ghost: 'text-primary-text hover:bg-primary-tint aria-expanded:bg-primary-tint',
        subtle: 'text-fg-muted hover:bg-surface-3 hover:text-fg aria-expanded:bg-surface-3',
        destructive: 'border-input bg-surface text-clash-text hover:bg-clash-tint',
        danger: 'bg-clash text-primary-foreground hover:shadow-1',
        link: 'rounded-sm px-0 text-primary-text underline-offset-4 hover:underline',
      },
      size: {
        default: 'h-9 px-4 has-data-[icon=inline-start]:pl-3 has-data-[icon=inline-end]:pr-3',
        sm: 'h-8 gap-1.5 px-3 text-[13px] [&_svg:not([class*="size-"])]:size-3.5',
        xs: 'h-6 gap-1 px-2 text-xs [&_svg:not([class*="size-"])]:size-3',
        lg: 'h-10 px-6 text-[15px]',
        icon: 'size-9',
        'icon-sm': 'size-8',
        'icon-xs': 'size-6 [&_svg:not([class*="size-"])]:size-3.5',
        'icon-lg': 'size-10',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
)

function Button({
  className,
  variant = 'default',
  size = 'default',
  asChild = false,
  ...props
}: React.ComponentProps<'button'> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean
  }) {
  const Comp = asChild ? Slot.Root : 'button'
  return (
    <Comp
      data-slot="button"
      data-variant={variant}
      data-size={size}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export { Button, buttonVariants }
