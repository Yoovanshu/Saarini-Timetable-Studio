/**
 * Queries and mutations for master data: halls, buildings, teachers, courses, programmes,
 * lookups and availability grids. Every mutation refreshes the lists that depend on it.
 * Depends on: lib/api (typed client), TanStack Query.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Schemas, unwrap } from '@/lib/api'

export type Hall = Schemas['HallOut']
export type Building = Schemas['BuildingOut']
export type Teacher = Schemas['TeacherOut']
export type Course = Schemas['CourseOut']
export type Programme = Schemas['ProgrammeOut']
export type LookupItem = Schemas['LookupItem-Output']
export type Grid = Record<string, Record<string, string>>
export type Match = Schemas['MatchOut']

export function useHalls() {
  return useQuery({ queryKey: ['halls'], queryFn: () => unwrap(api.GET('/api/halls')) })
}
export function useBuildings() {
  return useQuery({ queryKey: ['buildings'], queryFn: () => unwrap(api.GET('/api/buildings')) })
}
export function useTeachers() {
  return useQuery({ queryKey: ['teachers'], queryFn: () => unwrap(api.GET('/api/teachers')) })
}
export function useCourses() {
  return useQuery({ queryKey: ['courses'], queryFn: () => unwrap(api.GET('/api/courses')) })
}
export function useProgrammes() {
  return useQuery({ queryKey: ['programmes'], queryFn: () => unwrap(api.GET('/api/programmes')) })
}
export function useLookupList(kind: string) {
  return useQuery({
    queryKey: ['lookup', kind],
    queryFn: () => unwrap(api.GET('/api/lookups/{kind}', { params: { path: { kind } } })),
  })
}

function useInvalidate() {
  const qc = useQueryClient()
  return (...keys: string[]) => keys.forEach((k) => void qc.invalidateQueries({ queryKey: [k] }))
}

// ---- halls and buildings
export function useSaveHall() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (v: { id?: number; body: Record<string, unknown> }) =>
      v.id
        ? unwrap(
            api.PATCH('/api/halls/{hall_id}', {
              params: { path: { hall_id: v.id } },
              body: v.body as Schemas['HallUpdate'],
            }),
          )
        : unwrap(api.POST('/api/halls', { body: v.body as Schemas['HallIn'] })),
    onSuccess: () => inv('halls', 'buildings'),
  })
}
export function useDeleteHall() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE('/api/halls/{hall_id}', { params: { path: { hall_id: id } } })),
    onSuccess: () => inv('halls'),
  })
}
export function useSaveBuilding() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (v: { id?: number; body: Record<string, unknown> }) =>
      v.id
        ? unwrap(
            api.PATCH('/api/buildings/{building_id}', {
              params: { path: { building_id: v.id } },
              body: v.body as Schemas['BuildingUpdate'],
            }),
          )
        : unwrap(api.POST('/api/buildings', { body: v.body as Schemas['BuildingIn'] })),
    onSuccess: () => inv('buildings', 'halls'),
  })
}
export function useDeleteBuilding() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE('/api/buildings/{building_id}', { params: { path: { building_id: id } } })),
    onSuccess: () => inv('buildings', 'halls'),
  })
}

// ---- teachers
export function useSaveTeacher() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (v: { id?: number; body: Record<string, unknown> }) =>
      v.id
        ? unwrap(
            api.PATCH('/api/teachers/{teacher_id}', {
              params: { path: { teacher_id: v.id } },
              body: v.body as Schemas['TeacherUpdate'],
            }),
          )
        : unwrap(api.POST('/api/teachers', { body: v.body as Schemas['TeacherIn'] })),
    onSuccess: () => inv('teachers'),
  })
}
export function useDeleteTeacher() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE('/api/teachers/{teacher_id}', { params: { path: { teacher_id: id } } })),
    onSuccess: () => inv('teachers', 'availability'),
  })
}
export function checkTeacherDuplicates(name: string, excludeId?: number) {
  return unwrap(
    api.POST('/api/teachers/check-duplicates', { body: { name, exclude_id: excludeId ?? null } }),
  )
}
export function useMerge(entity: 'teachers' | 'courses') {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (body: { keep_id: number; merge_ids: number[] }) =>
      entity === 'teachers'
        ? unwrap(api.POST('/api/teachers/merge', { body }))
        : unwrap(api.POST('/api/courses/merge', { body })),
    onSuccess: () => inv(entity, 'availability'),
  })
}

// ---- courses
export function useSaveCourse() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (v: { id?: number; body: Record<string, unknown> }) =>
      v.id
        ? unwrap(
            api.PATCH('/api/courses/{course_id}', {
              params: { path: { course_id: v.id } },
              body: v.body as Schemas['CourseUpdate'],
            }),
          )
        : unwrap(api.POST('/api/courses', { body: v.body as Schemas['CourseIn'] })),
    onSuccess: () => inv('courses'),
  })
}
export function useDeleteCourse() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE('/api/courses/{course_id}', { params: { path: { course_id: id } } })),
    onSuccess: () => inv('courses'),
  })
}
export function useBulkCourses() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (body: Schemas['BulkIn']) => unwrap(api.POST('/api/courses/bulk', { body })),
    onSuccess: () => inv('courses'),
  })
}
export function useBulkDeleteCourses() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (ids: number[]) => unwrap(api.POST('/api/courses/bulk-delete', { body: { ids } })),
    onSuccess: () => inv('courses'),
  })
}
export function checkCourseDuplicates(name: string, code: string | null, excludeId?: number) {
  return unwrap(
    api.POST('/api/courses/check-duplicates', {
      body: { name, code, exclude_id: excludeId ?? null },
    }),
  )
}

// ---- programmes
export function useSaveProgramme() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (v: { id?: number; body: Record<string, unknown> }) =>
      v.id
        ? unwrap(
            api.PATCH('/api/programmes/{programme_id}', {
              params: { path: { programme_id: v.id } },
              body: v.body as Schemas['ProgrammeUpdate'],
            }),
          )
        : unwrap(api.POST('/api/programmes', { body: v.body as Schemas['ProgrammeIn'] })),
    onSuccess: () => inv('programmes', 'courses'),
  })
}
export function useDeleteProgramme() {
  const inv = useInvalidate()
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(
        api.DELETE('/api/programmes/{programme_id}', { params: { path: { programme_id: id } } }),
      ),
    onSuccess: () => inv('programmes'),
  })
}

// ---- availability
export function useAvailability(ownerType: string, ownerId: number | undefined) {
  return useQuery({
    queryKey: ['availability', ownerType, ownerId],
    queryFn: () =>
      unwrap(
        api.GET('/api/availability/{owner_type}/{owner_id}', {
          params: { path: { owner_type: ownerType, owner_id: ownerId as number } },
        }),
      ),
    enabled: ownerId !== undefined,
  })
}
export function useAllAvailability(ownerType: string) {
  return useQuery({
    queryKey: ['availability', ownerType, 'all'],
    queryFn: () =>
      unwrap(
        api.GET('/api/availability/{owner_type}', { params: { path: { owner_type: ownerType } } }),
      ),
  })
}
export function useSaveAvailability(ownerType: string, ownerId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { rev: number; grid: Grid }) =>
      unwrap(
        api.PUT('/api/availability/{owner_type}/{owner_id}', {
          params: { path: { owner_type: ownerType, owner_id: ownerId } },
          body,
        }),
      ),
    onSuccess: (data) => {
      qc.setQueryData(['availability', ownerType, ownerId], data)
      void qc.invalidateQueries({ queryKey: ['availability', ownerType, 'all'] })
    },
  })
}
