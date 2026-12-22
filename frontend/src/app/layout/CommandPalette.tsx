/**
 * Command palette (Ctrl/Cmd+K): jump to any page or settings section.
 * Later phases add teachers, halls, classes, courses and offerings as searchable items.
 * Depends on: components/ui/command (cmdk), app/nav, react-router.
 */
import { Settings } from 'lucide-react'
import { useEffect } from 'react'
import { useNavigate } from 'react-router'

import { NAV } from '@/app/nav'
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { SETTINGS_SECTIONS } from '@/features/settings/sections'
import { copy } from '@/lib/copy'

export function CommandPalette({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const navigate = useNavigate()

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        onOpenChange(!open)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onOpenChange])

  const go = (to: string) => {
    onOpenChange(false)
    navigate(to)
  }

  return (
    <CommandDialog open={open} onOpenChange={onOpenChange} title={copy.topbar.search}>
      <CommandInput placeholder={copy.palette.placeholder} />
      <CommandList>
        <CommandEmpty>{copy.palette.empty}</CommandEmpty>
        <CommandGroup heading={copy.palette.pages}>
          {NAV.map((item) => (
            <CommandItem
              key={item.to}
              value={`${item.label} ${item.keywords ?? ''}`}
              onSelect={() => go(item.to)}
            >
              <item.icon aria-hidden />
              {item.label}
            </CommandItem>
          ))}
        </CommandGroup>
        <CommandGroup heading={copy.palette.settings}>
          {SETTINGS_SECTIONS.map((s) => (
            <CommandItem
              key={s.path}
              value={`${copy.settings.title} ${s.label}`}
              onSelect={() => go(`/settings/${s.path}`)}
            >
              <Settings aria-hidden />
              {s.label}
            </CommandItem>
          ))}
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  )
}
