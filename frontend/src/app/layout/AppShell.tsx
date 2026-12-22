/** Signed-in layout: sidebar, top bar, the page, and the command palette. */
import { Suspense, useState } from 'react'
import { Outlet } from 'react-router'

import { ErrorBoundary } from '@/app/ErrorBoundary'
import { Loading } from '@/components/common/States'
import { GenerateDialog } from '@/features/generate/GenerateDialog'
import { useSettings } from '@/features/settings/useSettings'
import { ShortcutSheet } from '@/app/ShortcutSheet'
import { WhatsNew } from '@/app/WhatsNew'
import { copy } from '@/lib/copy'
import { useCurrentTerm } from '@/lib/term-store'

import { CommandPalette } from './CommandPalette'
import { Sidebar } from './Sidebar'
import { TopBar } from './TopBar'

export function AppShell() {
  const [paletteOpen, setPaletteOpen] = useState(false)
  const { data: settings } = useSettings()
  const { term } = useCurrentTerm()
  return (
    <div className="flex min-h-screen bg-bg" data-density={settings?.density ?? 'comfortable'}>
      <a
        href="#main"
        className="sr-only z-50 rounded-md bg-surface px-3 py-2 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        {copy.nav.skip}
      </a>
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar onSearch={() => setPaletteOpen(true)} />
        {term?.status === 'archived' && (
          <p
            role="status"
            className="mx-6 mb-2 rounded-lg bg-warning-tint px-4 py-2 text-[13px] text-warning-text"
          >
            {copy.termsAdmin.archivedBanner}
          </p>
        )}
        <main id="main" className="flex-1 px-6 pt-2 pb-10">
          <ErrorBoundary>
            <Suspense fallback={<Loading />}>
              <Outlet />
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
      <GenerateDialog />
      <ShortcutSheet />
      <WhatsNew />
    </div>
  )
}
