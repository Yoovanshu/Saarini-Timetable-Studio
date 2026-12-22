/**
 * First-run status (has the setup wizard been completed?).
 * Depends on: lib/api, TanStack Query.
 */
import { useQuery } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api'

export function useSetupStatus() {
  return useQuery({
    queryKey: ['setup-status'],
    queryFn: () => unwrap(api.GET('/api/setup/status')),
    staleTime: 0,
  })
}
