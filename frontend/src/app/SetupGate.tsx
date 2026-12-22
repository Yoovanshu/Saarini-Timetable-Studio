/**
 * Decides what a visitor sees: the setup wizard (fresh install) or the app.
 * Depends on: features/setup/useSetupStatus.
 */
import { Outlet } from 'react-router'

import { ErrorState, Loading } from '@/components/common/States'
import { SetupWizard } from '@/features/setup/SetupWizard'
import { useSetupStatus } from '@/features/setup/useSetupStatus'

export function SetupGate() {
  const status = useSetupStatus()
  if (status.isLoading) return <Loading />
  if (status.error)
    return (
      <div className="p-10">
        <ErrorState error={status.error} onRetry={() => void status.refetch()} />
      </div>
    )
  if (!status.data?.setup_completed) return <SetupWizard />
  return <Outlet />
}
