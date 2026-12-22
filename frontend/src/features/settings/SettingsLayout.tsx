/** Settings page with a section list on the left and the chosen section on the right. */
import { NavLink, Outlet } from 'react-router'

import { PageHeader } from '@/components/common/PageHeader'
import { copy } from '@/lib/copy'
import { cn } from '@/lib/utils'

import { SETTINGS_SECTIONS } from './sections'

export function SettingsLayout() {
  return (
    <div>
      <PageHeader title={copy.settings.title} />
      <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
        <nav aria-label={copy.settings.title} className="flex shrink-0 flex-col gap-0.5 lg:w-60">
          {SETTINGS_SECTIONS.map((s) => (
            <NavLink
              key={s.path}
              to={s.path}
              className={({ isActive }) =>
                cn(
                  'rounded-full px-4 py-2 text-sm font-medium transition-colors',
                  isActive ? 'bg-selected text-selected-fg' : 'text-fg-muted hover:bg-surface-3',
                )
              }
            >
              {s.label}
            </NavLink>
          ))}
        </nav>
        <div className="min-w-0 flex-1">
          <Outlet />
        </div>
      </div>
    </div>
  )
}
