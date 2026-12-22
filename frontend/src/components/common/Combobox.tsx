/**
 * Searchable dropdown used everywhere a teacher, course, hall, building or class is chosen
 * (spec 11.5). Optional "Create '…'" row so you never have to leave the form.
 * Depends on: components/ui popover + command (cmdk).
 */
import { Check, ChevronsUpDown, Plus } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

export type ComboOption = { value: string; label: string; hint?: string; keywords?: string }

export function Combobox({
  options,
  value,
  onChange,
  onCreate,
  placeholder = copy.combobox.placeholder,
  ariaLabel,
  id,
  disabled,
  className,
  allowClear,
  clearLabel,
}: {
  options: ComboOption[]
  value: string | null
  onChange: (value: string | null) => void
  onCreate?: (text: string) => void
  placeholder?: string
  ariaLabel?: string
  id?: string
  disabled?: boolean
  className?: string
  allowClear?: boolean
  clearLabel?: string
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const selected = options.find((o) => o.value === value)
  const exact = options.some((o) => o.label.toLowerCase() === query.trim().toLowerCase())
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          type="button"
          variant="outline"
          role="combobox"
          aria-expanded={open}
          aria-label={ariaLabel}
          disabled={disabled}
          className={cn(
            'h-9 w-full justify-between rounded-md border-input px-3 font-normal text-fg hover:bg-surface',
            !selected && 'text-fg-subtle',
            className,
          )}
        >
          <span className="truncate">{selected ? selected.label : placeholder}</span>
          <ChevronsUpDown className="size-4 text-fg-subtle" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-(--radix-popover-trigger-width) min-w-64 p-0" align="start">
        <Command>
          <CommandInput placeholder={copy.combobox.search} value={query} onValueChange={setQuery} />
          <CommandList>
            <CommandEmpty>{copy.combobox.none}</CommandEmpty>
            <CommandGroup>
              {allowClear && (
                <CommandItem
                  value="__clear"
                  onSelect={() => {
                    onChange(null)
                    setOpen(false)
                  }}
                >
                  <span className="text-fg-muted">{clearLabel}</span>
                </CommandItem>
              )}
              {options.map((o) => (
                <CommandItem
                  key={o.value}
                  value={`${o.label} ${o.keywords ?? ''} ${o.value}`}
                  onSelect={() => {
                    onChange(o.value)
                    setOpen(false)
                    setQuery('')
                  }}
                >
                  <Check
                    className={cn('size-4', o.value === value ? 'opacity-100' : 'opacity-0')}
                    aria-hidden
                  />
                  <span className="flex-1 truncate">{o.label}</span>
                  {o.hint && <span className="text-xs text-fg-subtle">{o.hint}</span>}
                </CommandItem>
              ))}
            </CommandGroup>
            {onCreate && query.trim() && !exact && (
              <CommandGroup>
                <CommandItem
                  value={`__create ${query}`}
                  onSelect={() => {
                    onCreate(query.trim())
                    setOpen(false)
                    setQuery('')
                  }}
                >
                  <Plus className="size-4" aria-hidden />
                  {copy.combobox.create(query.trim())}
                </CommandItem>
              </CommandGroup>
            )}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
