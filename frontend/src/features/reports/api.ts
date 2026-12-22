/** Report data for one timetable version, and the free-hall finder. */
import { useQuery } from '@tanstack/react-query'

import { api, type Schemas, unwrap } from '@/lib/api'

export type WorkloadRow = Schemas['WorkloadRow']
export type Utilisation = Schemas['UtilisationOut']
export type ClassLoadRow = Schemas['ClassLoadRow']
export type PrefRow = Schemas['PrefRow']
export type FreeHall = Schemas['FreeHall']

const q = (version: number) => ({ params: { query: { version } } })

export function useWorkload(version: number | undefined) {
  return useQuery({
    queryKey: ['report', 'workload', version],
    queryFn: () => unwrap(api.GET('/api/reports/workload', q(version as number))),
    enabled: !!version,
  })
}
export function useUtilisation(version: number | undefined) {
  return useQuery({
    queryKey: ['report', 'utilisation', version],
    queryFn: () => unwrap(api.GET('/api/reports/utilisation', q(version as number))),
    enabled: !!version,
  })
}
export function useClassLoad(version: number | undefined) {
  return useQuery({
    queryKey: ['report', 'class-load', version],
    queryFn: () => unwrap(api.GET('/api/reports/class-load', q(version as number))),
    enabled: !!version,
  })
}
export function usePreferences(version: number | undefined) {
  return useQuery({
    queryKey: ['report', 'preferences', version],
    queryFn: () => unwrap(api.GET('/api/reports/preferences', q(version as number))),
    enabled: !!version,
  })
}

export function fetchFreeHalls(
  version: number,
  day: number,
  periods: number[],
  minSeats: number,
  features: string[],
) {
  return unwrap(
    api.GET('/api/tools/free-halls', {
      params: {
        query: {
          version,
          day,
          periods: periods.join(','),
          min_seats: minSeats,
          features: features.join(','),
        },
      },
    }),
  )
}
