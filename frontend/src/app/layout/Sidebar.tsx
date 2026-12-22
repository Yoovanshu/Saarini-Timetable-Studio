/**
 * Collapsible left navigation (Material navigation drawer / rail).
 * On the timetable it starts as a rail to give the grid room.
 * Depends on: app/nav, react-router NavLink, lib/storage (remembers collapsed state).
 */
import { PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { useState } from 'react'
import { NavLink, useLocation } from 'react-router'

import { NAV } from '@/app/nav'
import { Wordmark } from '@/components/common/Wordmark'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { copy } from '@/lib/copy'
import { safeStorage } from '@/lib/storage'
import { cn } from '@/lib/utils'

const KEY = 'saarini.navCollapsed'

export function Sidebar() {
  const [userCollapsed, setUserCollapsed] = useState(safeStorage.get(KEY) === '1')
  // The timetable needs the width: the menu starts as a rail there (expandable for the visit).
  const wide = useLocation().pathname.startsWith('/timetable')
  const [expandedHere, setExpandedHere] = useState(false)
  const collapsed = userCollapsed || (wide && !expandedHere)
  const toggle = () => {
    if (wide && !userCollapsed) return setExpandedHere((e) => !e)
    setUserCollapsed((c) => {
      safeStorage.set(KEY, c ? '0' : '1')
      return !c
    })
  }
  return (
    <aside
      className={cn(
        'sticky top-0 flex h-screen shrink-0 flex-col gap-1 bg-bg py-3 transition-[width] duration-200',
        collapsed ? 'w-[72px] px-3' : 'w-[232px] px-3',
      )}
    >
      <div className={cn('flex h-12 items-center', collapsed ? 'justify-center' : 'px-3')}>
        {collapsed ? (
          <span
            lang="hi"
            className="text-lg font-medium text-primary-text"
            aria-label={copy.app.name}
          >
            सा
          </span>
        ) : (
          <Wordmark />
        )}
      </div>
      <nav aria-label={copy.nav.mainLabel} className="mt-2 flex flex-1 flex-col gap-0.5">
        {NAV.map((item) => {
          const link = (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                cn(
                  'flex h-10 items-center gap-3 rounded-full text-sm font-medium transition-colors duration-150',
                  collapsed ? 'justify-center px-0' : 'px-4',
                  isActive
                    ? 'bg-selected text-selected-fg'
                    : 'text-fg-muted hover:bg-surface-3 hover:text-fg',
                )
              }
            >
              <item.icon className="size-[18px] shrink-0" aria-hidden />
              {collapsed ? <span className="sr-only">{item.label}</span> : item.label}
            </NavLink>
          )
          return collapsed ? (
            <Tooltip key={item.to}>
              <TooltipTrigger asChild>{link}</TooltipTrigger>
              <TooltipContent side="right">{item.label}</TooltipContent>
            </Tooltip>
          ) : (
            link
          )
        })}
      </nav>
      <div className={cn('flex', collapsed ? 'justify-center' : 'px-1')}>
        <Button
          variant="subtle"
          size="icon"
          onClick={toggle}
          aria-label={collapsed ? copy.nav.expand : copy.nav.collapse}
        >
          {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
        </Button>
      </div>
    </aside>
  )
}
