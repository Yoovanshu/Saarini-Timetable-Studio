/**
 * Import / Export (spec 11.4): a card per list (download template, import, export) and recent
 * imports with Undo, and the student-groups file. Depends on: features/imports/api, ImportWizard,
 * StudentGroupsCard.
 */
import { useQueryClient } from '@tanstack/react-query'
import { Download, FileSpreadsheet, FileUp, History, RotateCcw } from 'lucide-react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { PageHeader } from '@/components/common/PageHeader'
import { Panel } from '@/components/common/Panel'
import { ErrorState, Loading } from '@/components/common/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { useCurrentTerm } from '@/lib/term-store'

import {
  useImportEntities,
  useRecentImports,
  useUndoImport,
  type WorkbookResult,
  workbookRequest,
} from './api'
import { ImportWizard } from './ImportWizard'
import { StudentGroupsCard } from './StudentGroupsCard'

function WorkbookCard({ termId, termName }: { termId: number; termName: string }) {
  const qc = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [result, setResult] = useState<WorkbookResult | null>(null)
  const [busy, setBusy] = useState(false)
  const errors = (result?.sheets ?? []).reduce((a, s) => a + (s.summary.error ?? 0), 0)
  const run = async (kind: 'preview' | 'commit', f: File) => {
    setBusy(true)
    try {
      const r = await workbookRequest(kind, termId, f)
      setResult(r)
      if (kind === 'commit') {
        toast.success(copy.workbook.done)
        setFile(null)
        void qc.invalidateQueries()
      }
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Panel
      title={copy.workbook.title}
      description={`${copy.workbook.intro} ${copy.imports.forTerm(termName)}.`}
      className="mb-6"
    >
      <ol className="mb-4 list-decimal space-y-1 pl-5 text-[13px] text-fg-muted">
        {copy.workbook.steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-2">
        <Button asChild>
          <a href={`/api/imports/setup-template/${termId}`} download>
            <Download />
            {copy.workbook.template}
          </a>
        </Button>
        <Button variant="outline" asChild>
          <a href={`/api/exports/workbook/${termId}`} download>
            <Download />
            {copy.workbook.download}
          </a>
        </Button>
        <>
          <input
            ref={input}
            type="file"
            accept=".xlsx,.xls,.ods"
            className="sr-only"
            aria-label={copy.workbook.upload}
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) {
                setFile(f)
                setResult(null)
                void run('preview', f)
              }
              e.target.value = ''
            }}
          />
          <Button variant="tonal" disabled={busy} onClick={() => input.current?.click()}>
            <FileUp />
            {busy && !result ? copy.workbook.previewing : copy.workbook.upload}
          </Button>
        </>
      </div>
      {result && (
        <div className="mt-4 flex flex-col gap-3">
          {result.sheets.length === 0 ? (
            <p className="text-fg-muted">{copy.workbook.noSheets}</p>
          ) : (
            <table className="w-full max-w-2xl text-sm">
              <thead>
                <tr className="border-b border-border-strong text-left text-fg-muted">
                  <th className="py-2 pr-3 font-medium">{copy.workbook.sheet}</th>
                  {['new', 'update', 'unchanged', 'error'].map((k) => (
                    <th key={k} className="py-2 pr-3 text-right font-medium">
                      {copy.imports.summary[k]}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.sheets.map((s) => (
                  <tr key={s.entity} className="border-b border-border align-top">
                    <td className="py-2 pr-3">
                      {s.label}
                      {s.errors.slice(0, 2).map((m) => (
                        <span key={m} className="block text-[13px] text-clash-text">
                          {m}
                        </span>
                      ))}
                      {(s.warnings ?? []).slice(0, 2).map((m) => (
                        <span key={m} className="block text-[13px] text-warning-text">
                          {m}
                        </span>
                      ))}
                    </td>
                    {['new', 'update', 'unchanged', 'error'].map((k) => (
                      <td key={k} className="py-2 pr-3 text-right tabular">
                        {s.summary[k] ?? 0}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {file && result.import_id == null && result.sheets.length > 0 && (
            <div>
              <Button disabled={busy || errors > 0} onClick={() => void run('commit', file)}>
                {copy.workbook.commit}
              </Button>
            </div>
          )}
        </div>
      )}
    </Panel>
  )
}

export function ImportExportPage() {
  const { term } = useCurrentTerm()
  const entities = useImportEntities()
  const recent = useRecentImports()
  const undo = useUndoImport()
  const [wizard, setWizard] = useState<string | null>(null)
  const [undoing, setUndoing] = useState<number | null>(null)

  return (
    <div>
      <PageHeader title={copy.imports.title} description={copy.imports.intro} />
      {term && <WorkbookCard termId={term.id} termName={term.name} />}
      {term && <StudentGroupsCard termId={term.id} />}
      {entities.isLoading ? (
        <Loading />
      ) : entities.error ? (
        <ErrorState error={entities.error} onRetry={() => void entities.refetch()} />
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-4">
          {(entities.data ?? []).map((e) => (
            <li key={e.entity} className="flex flex-col gap-3 rounded-xl bg-surface p-5">
              <div className="flex items-center gap-3">
                <span className="grid size-10 place-items-center rounded-full bg-primary-tint text-primary-text">
                  <FileSpreadsheet className="size-5" aria-hidden />
                </span>
                <div>
                  <h2 className="font-medium text-ink">
                    {copy.imports.entities[e.entity] ?? e.label}
                  </h2>
                  <p className="text-[13px] text-fg-muted">{copy.imports.entityHelp[e.entity]}</p>
                </div>
              </div>
              <div className="mt-auto flex flex-wrap gap-2">
                <Button variant="ghost" size="sm" asChild>
                  <a href={`/api/imports/templates/${e.entity}`} download>
                    <Download />
                    {copy.imports.template}
                  </a>
                </Button>
                <Button variant="ghost" size="sm" asChild>
                  <a
                    href={`/api/exports/${e.entity}${e.term_scoped && term ? `?term_id=${term.id}` : ''}`}
                    download
                  >
                    <FileSpreadsheet />
                    {copy.imports.export}
                  </a>
                </Button>
                <Button size="sm" variant="tonal" onClick={() => setWizard(e.entity)}>
                  <FileUp />
                  {copy.imports.import}
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <Panel title={copy.imports.recent} className="mt-8">
        {recent.isLoading ? (
          <Loading />
        ) : (recent.data ?? []).length === 0 ? (
          <p className="flex items-center gap-2 text-fg-muted">
            <History className="size-4" aria-hidden />
            {copy.imports.recentEmpty}
          </p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border-strong text-left text-fg-muted">
                <th className="py-2 pr-3 font-medium">{copy.audit.when}</th>
                <th className="py-2 pr-3 font-medium">{copy.audit.what}</th>
                <th className="py-2 pr-3 font-medium">{copy.audit.who}</th>
                <th className="py-2 pr-3 font-medium">{copy.audit.details}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(recent.data ?? []).map((r) => (
                <tr key={r.id} className="border-b border-border">
                  <td className="py-2 pr-3 whitespace-nowrap text-fg-muted tabular">
                    {formatDateTime(r.at)}
                  </td>
                  <td className="py-2 pr-3">
                    {copy.imports.entities[r.entity] ?? r.label}
                    {r.filename && (
                      <span className="block text-[13px] text-fg-subtle">{r.filename}</span>
                    )}
                  </td>
                  <td className="py-2 pr-3">{r.username}</td>
                  <td className="py-2 pr-3 text-fg-muted tabular">
                    {Object.entries(r.stats)
                      .filter(([k, n]) => Number(n) > 0 && ['new', 'update', 'delete'].includes(k))
                      .map(([k, n]) => `${n} ${copy.imports.summary[k]}`)
                      .join(', ')}
                  </td>
                  <td className="py-2 text-right">
                    {r.undone_at ? (
                      <Badge variant="neutral">{copy.imports.undone}</Badge>
                    ) : (
                      <Button variant="ghost" size="sm" onClick={() => setUndoing(r.id)}>
                        <RotateCcw />
                        {copy.imports.undo}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
      {wizard && (
        <ImportWizard
          entity={wizard}
          termId={term?.id}
          open
          onOpenChange={(o) => !o && setWizard(null)}
        />
      )}
      <ConfirmDialog
        open={undoing !== null}
        onOpenChange={(o) => !o && setUndoing(null)}
        title={copy.imports.undoTitle}
        body={copy.imports.undoBody}
        actionLabel={copy.imports.undo}
        busy={undo.isPending}
        onConfirm={() =>
          undoing !== null &&
          undo.mutate(undoing, {
            onSuccess: () => {
              toast.success(copy.imports.undoDone)
              setUndoing(null)
            },
            onError: (e) => toast.error(errorMessage(e)),
          })
        }
      />
    </div>
  )
}
