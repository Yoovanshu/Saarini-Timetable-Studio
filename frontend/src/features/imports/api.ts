/** Import/export API helpers: parse a file, preview, commit, recent imports, undo. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, postForm, type Schemas, unwrap } from '@/lib/api'

export type ImportBody = Schemas['ImportBody']
export type Preview = Schemas['PreviewOut']
export type ParseResult = Schemas['ParseOut']
export type ImportEntity = Schemas['EntityOut']

export const ENTITY_QUERY_KEYS: Record<string, string[]> = {
  halls: ['halls', 'buildings', 'lookup'],
  teachers: ['teachers', 'lookup'],
  teacher_availability: ['availability'],
  hall_availability: ['availability'],
  programmes: ['programmes'],
  courses: ['courses', 'programmes', 'lookup'],
  classes: ['cohorts', 'offerings', 'precheck', 'class-load'],
  groups: ['cohorts', 'offerings', 'precheck', 'class-load'],
  elective_options: ['cohorts', 'offerings', 'precheck', 'tutorial-groups'],
  combinations: ['cohorts', 'offerings', 'precheck', 'class-load'],
  student_choices: ['cohorts', 'precheck'],
  offerings: ['offerings', 'cohorts', 'precheck', 'class-load'],
  course_plan: ['offerings', 'cohorts', 'precheck', 'class-load', 'tutorial-groups'],
  teacher_allocation: ['offerings', 'precheck', 'tutorial-groups'],
}

/** Read a file's sheets. `entity` lets the server offer a joined all-colleges sheet (student choices). */
export function parseFile(file: File, entity?: string): Promise<ParseResult> {
  const form = new FormData()
  form.append('file', file)
  const query = entity ? `?entity=${encodeURIComponent(entity)}` : ''
  return postForm<ParseResult>(`/api/imports/parse${query}`, form)
}

/** Split text copied from Excel (tab-separated, one row per line). */
export function parsePasted(text: string): string[][] {
  return text
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .filter((line) => line.trim() !== '')
    .map((line) => line.split('\t').map((c) => c.trim()))
}

export function previewImport(entity: string, body: ImportBody): Promise<Preview> {
  return unwrap(api.POST('/api/imports/{entity}/preview', { params: { path: { entity } }, body }))
}

export function useCommitImport(entity: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: ImportBody) =>
      unwrap(api.POST('/api/imports/{entity}/commit', { params: { path: { entity } }, body })),
    onSuccess: () => {
      for (const k of [...(ENTITY_QUERY_KEYS[entity] ?? []), 'imports', 'backups'])
        void qc.invalidateQueries({ queryKey: [k] })
    },
  })
}

export function useImportEntities() {
  return useQuery({
    queryKey: ['import-entities'],
    queryFn: () => unwrap(api.GET('/api/imports/entities')),
  })
}

export function useRecentImports() {
  return useQuery({ queryKey: ['imports'], queryFn: () => unwrap(api.GET('/api/imports')) })
}

export function useUndoImport() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.POST('/api/imports/{import_id}/undo', { params: { path: { import_id: id } } })),
    onSuccess: (rec) => {
      for (const k of [...(ENTITY_QUERY_KEYS[rec.entity] ?? []), 'imports', 'backups'])
        void qc.invalidateQueries({ queryKey: [k] })
    },
  })
}

export type SheetResult = Schemas['SheetResultOut']
export type WorkbookResult = Schemas['WorkbookOut']

export function workbookRequest(
  kind: 'preview' | 'commit',
  termId: number,
  file: File,
  skipErrors = false,
): Promise<WorkbookResult> {
  const form = new FormData()
  form.append('file', file)
  const q = kind === 'commit' && skipErrors ? '?skip_errors=true' : ''
  return postForm<WorkbookResult>(`/api/imports/workbook/${termId}/${kind}${q}`, form)
}
