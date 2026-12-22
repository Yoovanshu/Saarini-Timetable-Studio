/**
 * Import wizard (spec 12): choose a file or paste cells, pick the sheet, match columns
 * (auto-matched, remembered per list), review every row with fixes inline, decide unknown
 * values (create new or same as an existing one), choose the mode, then import. Every import
 * makes a backup first and can be undone. A required column the file does not have can be
 * filled with one value for every row ("use one value"), for example the class of a Google
 * Form sheet. Depends on: features/imports/api, components/ui, features/classes, features/master.
 */
import { useQuery } from '@tanstack/react-query'
import { AlertCircle, FileUp, Loader2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { useCohorts } from '@/features/classes/api'
import { useProgrammes } from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { safeStorage } from '@/lib/storage'
import { cn } from '@/lib/utils'

import { type ImportBody, parseFile, parsePasted, previewImport, useCommitImport } from './api'

type Mode = 'add' | 'upsert' | 'replace'
const IGNORE = '__ignore'
const PAGE = 100
/** Columns whose one value is a class name, picked from the term's classes. */
const CLASS_COLUMNS = new Set(['classes', 'class', 'lectures_with'])

function rememberedMapping(entity: string, headers: string[]): Record<string, string> | null {
  const raw = safeStorage.get(`saarini.importMapping.${entity}.${headers.join('|')}`)
  try {
    return raw ? (JSON.parse(raw) as Record<string, string>) : null
  } catch {
    return null
  }
}

const STATUS_VARIANT: Record<
  string,
  'success' | 'default' | 'neutral' | 'destructive' | 'warning'
> = {
  new: 'success',
  update: 'default',
  unchanged: 'neutral',
  skip: 'neutral',
  error: 'destructive',
}

/** One value for a whole column: a pick from known classes or programmes, or a typed value. */
function FillControl({
  column,
  value,
  classes,
  programmes,
  onChange,
}: {
  column: { key: string; label: string }
  value: string
  classes: string[]
  programmes: string[]
  onChange: (v: string) => void
}) {
  const options = CLASS_COLUMNS.has(column.key)
    ? classes
    : column.key === 'programme'
      ? programmes
      : []
  if (options.length === 0)
    return (
      <Input
        className="w-72"
        value={value}
        placeholder={copy.imports.oneValuePlaceholder(column.label)}
        aria-label={copy.imports.oneValueFor(column.label)}
        onChange={(e) => onChange(e.target.value)}
      />
    )
  return (
    <Select value={value || undefined} onValueChange={onChange}>
      <SelectTrigger size="sm" className="w-72" aria-label={copy.imports.oneValueFor(column.label)}>
        <SelectValue placeholder={copy.imports.oneValuePick} />
      </SelectTrigger>
      <SelectContent>
        {options.map((o) => (
          <SelectItem key={o} value={o}>
            {o}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export function ImportWizard({
  entity,
  termId,
  open,
  onOpenChange,
}: {
  entity: string
  termId?: number
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const label = copy.imports.entities[entity] ?? entity
  const [step, setStep] = useState<'source' | 'columns' | 'review'>('source')
  const [filename, setFilename] = useState('')
  const [sheets, setSheets] = useState<{ name: string; rows: string[][] }[]>([])
  const [sheetIdx, setSheetIdx] = useState(0)
  const [pasted, setPasted] = useState('')
  const [reading, setReading] = useState(false)
  const [readError, setReadError] = useState('')
  const [table, setTable] = useState<string[][]>([])
  const [mapping, setMapping] = useState<Record<string, string> | null>(null)
  const [mode, setMode] = useState<Mode>('upsert')
  const [resolutions, setResolutions] = useState<Record<string, Record<string, string>>>({})
  const [rowMatches, setRowMatches] = useState<Record<string, number>>({})
  const [skipErrors, setSkipErrors] = useState(false)
  const [fills, setFills] = useState<Record<string, { label: string; value: string }>>({})
  const [onlyProblems, setOnlyProblems] = useState(false)
  const [shown, setShown] = useState(PAGE)
  const commit = useCommitImport(entity)

  const headers = table[0] ?? []
  const rows = useMemo(() => table.slice(1), [table])
  // "Use one value": each filled column is appended to the headers and to every row
  const fillKeys = Object.keys(fills)
  const sentHeaders = [...headers, ...fillKeys.map((k) => fills[k].label)]
  const sentRows = rows.map((r) => [
    ...headers.map((_, i) => r[i] ?? ''),
    ...fillKeys.map((k) => fills[k].value),
  ])
  const sentMapping = mapping
    ? {
        ...mapping,
        ...Object.fromEntries(fillKeys.map((k, i) => [String(headers.length + i), k])),
      }
    : null
  const body: ImportBody = {
    headers: sentHeaders,
    rows: sentRows,
    mapping: sentMapping,
    mode,
    resolutions,
    row_matches: rowMatches,
    skip_errors: skipErrors,
    filename,
    term_id: termId ?? null,
  }
  const preview = useQuery({
    queryKey: ['import-preview', entity, JSON.stringify(body)],
    queryFn: () => previewImport(entity, body),
    enabled: step !== 'source' && headers.length > 0,
    placeholderData: (prev) => prev,
    staleTime: Infinity,
  })
  const p = preview.data
  const effectiveMapping = mapping ?? p?.mapping ?? {}
  const columnLabel = Object.fromEntries((p?.columns ?? []).map((c) => [c.key, c.label]))

  const loadTable = (t: string[][], name: string) => {
    setTable(t)
    setFilename(name)
    setMapping(rememberedMapping(entity, t[0] ?? []))
    setStep('columns')
  }

  const pickSheet = (all: { name: string; rows: string[][]; joined?: boolean }[], name: string) => {
    const preferred = all.findIndex((s) => s.name.toLowerCase() === label.toLowerCase())
    // the server marks the sheet it made by joining one worksheet per college, and lists it first
    // only when the sheet titles are plainly colleges: nothing else is ever chosen by default
    const joinedFirst = all[0]?.joined ? 0 : -1
    const firstData = all.findIndex(
      (s) =>
        !s.joined &&
        !['instructions', 'example'].includes(s.name.toLowerCase()) &&
        s.rows.length > 0,
    )
    const idx = joinedFirst >= 0 ? 0 : preferred >= 0 ? preferred : Math.max(0, firstData)
    setSheets(all)
    setSheetIdx(idx)
    if (all.length === 1) loadTable(all[0].rows, name)
  }

  const onFile = async (file: File | undefined) => {
    if (!file) return
    setReading(true)
    setReadError('')
    try {
      const res = await parseFile(file, entity)
      setFilename(res.filename)
      pickSheet(res.sheets, res.filename)
    } catch (e) {
      setReadError(errorMessage(e))
    } finally {
      setReading(false)
    }
  }

  const setCell = (rowIndex: number, col: number, value: string) =>
    setTable((t) =>
      t.map((r, i) => (i === rowIndex + 1 ? r.map((c, j) => (j === col ? value : c)) : r)),
    )

  const doCommit = () =>
    commit.mutate(body, {
      onSuccess: (res) => {
        if (mapping)
          safeStorage.set(
            `saarini.importMapping.${entity}.${headers.join('|')}`,
            JSON.stringify(mapping),
          )
        toast.success(copy.imports.committed(res.summary))
        onOpenChange(false)
      },
      onError: (e) => toast.error(errorMessage(e)),
    })

  const summary = p?.summary ?? {}
  const toImport = (summary.new ?? 0) + (summary.update ?? 0)
  const blocked =
    !p ||
    p.missing_columns.length > 0 ||
    (!skipErrors && (summary.error ?? 0) > 0) ||
    (toImport === 0 && !(summary.delete ?? 0))
  const keyedRows = (p?.rows ?? []).filter(
    (r) => !onlyProblems || r.status === 'error' || r.warnings.length > 0,
  )
  const fillable = (p?.columns ?? []).filter(
    (c) => c.required && (p?.missing_columns.includes(c.label) || fills[c.key] !== undefined),
  )
  const cohorts = useCohorts(termId)
  const programmes = useProgrammes()
  const classNames = (cohorts.data ?? []).map((c) => c.display_name)
  const programmeCodes = (programmes.data ?? []).map((pr) => pr.code)
  const mappedCols = Object.entries(effectiveMapping)
    .filter(([, v]) => v)
    .map(([k, v]) => ({ idx: Number(k), key: v }))

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] grid-rows-[auto_1fr_auto] sm:max-w-5xl">
        <DialogHeader>
          <DialogTitle>{copy.imports.wizardTitle(label)}</DialogTitle>
          <DialogDescription>
            {(['source', 'columns', 'review'] as const).map((s, i) => (
              <span
                key={s}
                className={cn('mr-4', step === s ? 'font-medium text-fg' : 'text-fg-subtle')}
              >
                {i + 1}. {copy.imports.steps[s]}
              </span>
            ))}
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 overflow-y-auto pr-1">
          {step === 'source' && (
            <div className="grid gap-8 md:grid-cols-2">
              <div className="flex flex-col gap-3">
                <Button variant="tonal" size="lg" asChild className="self-start">
                  <label className="cursor-pointer">
                    <FileUp />
                    {copy.imports.chooseFile}
                    <input
                      type="file"
                      accept=".xlsx,.xlsm,.xls,.ods,.csv,.tsv,.txt"
                      className="sr-only"
                      onChange={(e) => void onFile(e.target.files?.[0])}
                    />
                  </label>
                </Button>
                <p className="text-[13px] text-fg-subtle">{copy.imports.fileHelp}</p>
                {reading && (
                  <p className="flex items-center gap-2 text-fg-muted">
                    <Loader2 className="size-4 animate-spin" aria-hidden />
                    {copy.imports.reading}
                  </p>
                )}
                {readError && (
                  <p role="alert" className="rounded-md bg-clash-tint px-3 py-2 text-clash-text">
                    {readError}
                  </p>
                )}
                {sheets.length > 1 && (
                  <div className="flex flex-col gap-2">
                    <Label htmlFor="sheet">{copy.imports.sheet}</Label>
                    <Select value={String(sheetIdx)} onValueChange={(v) => setSheetIdx(Number(v))}>
                      <SelectTrigger id="sheet" className="w-72">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {sheets.map((s, i) => (
                          <SelectItem key={s.name} value={String(i)}>
                            {s.name} ({copy.imports.rowsFound(Math.max(0, s.rows.length - 1))})
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <Button
                      className="self-start"
                      onClick={() => loadTable(sheets[sheetIdx].rows, filename)}
                    >
                      {copy.common.next}
                    </Button>
                  </div>
                )}
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="paste">{copy.imports.orPaste}</Label>
                <Textarea
                  id="paste"
                  rows={8}
                  value={pasted}
                  onChange={(e) => setPasted(e.target.value)}
                  placeholder={copy.imports.pastePlaceholder}
                  className="font-mono text-xs"
                />
                <Button
                  variant="outline"
                  className="self-start"
                  disabled={!pasted.trim()}
                  onClick={() => loadTable(parsePasted(pasted), '')}
                >
                  {copy.imports.usePasted}
                </Button>
              </div>
            </div>
          )}

          {step === 'columns' && (
            <div className="flex flex-col gap-4">
              {p && p.missing_columns.length > 0 && (
                <p
                  role="alert"
                  className="flex items-center gap-2 rounded-md bg-warning-tint px-3 py-2 text-warning-text"
                >
                  <AlertCircle className="size-4" aria-hidden />
                  {copy.imports.missing(p.missing_columns.join(', '))}
                </p>
              )}
              {fillable.length > 0 && (
                <section className="rounded-lg bg-surface-2 p-4">
                  <h3 className="font-medium text-fg">{copy.imports.oneValueTitle}</h3>
                  <p className="mb-3 text-[13px] text-fg-muted">{copy.imports.oneValueIntro}</p>
                  <ul className="flex flex-col gap-2">
                    {fillable.map((c) => (
                      <li key={c.key} className="flex flex-wrap items-center gap-3">
                        <span className="min-w-40 font-medium">{c.label}</span>
                        <FillControl
                          column={c}
                          value={fills[c.key]?.value ?? ''}
                          classes={classNames}
                          programmes={programmeCodes}
                          onChange={(value) =>
                            setFills((f) => {
                              const next = { ...f }
                              if (value) next[c.key] = { label: c.label, value }
                              else delete next[c.key]
                              return next
                            })
                          }
                        />
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border-strong text-left text-fg-muted">
                    <th className="py-2 pr-3 font-medium">{copy.imports.fileColumn}</th>
                    <th className="py-2 pr-3 font-medium">{copy.imports.matchesTo}</th>
                    <th className="py-2 font-medium">{copy.imports.sample}</th>
                  </tr>
                </thead>
                <tbody>
                  {headers.map((h, i) => (
                    <tr key={i} className="border-b border-border">
                      <td className="py-2 pr-3 font-medium">{h || `(${i + 1})`}</td>
                      <td className="py-2 pr-3">
                        <Select
                          value={effectiveMapping[String(i)] || IGNORE}
                          onValueChange={(v) =>
                            setMapping({ ...effectiveMapping, [String(i)]: v === IGNORE ? '' : v })
                          }
                        >
                          <SelectTrigger
                            size="sm"
                            className="w-56"
                            aria-label={`${copy.imports.matchesTo}: ${h}`}
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value={IGNORE}>{copy.imports.ignore}</SelectItem>
                            {(p?.columns ?? []).map((c) => (
                              <SelectItem key={c.key} value={c.key}>
                                {c.label}
                                {c.required ? ' ✱' : ''}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </td>
                      <td className="py-2 text-fg-subtle">
                        {rows
                          .slice(0, 3)
                          .map((r) => r[i])
                          .filter(Boolean)
                          .join(', ')}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {step === 'review' && p && (
            <div className="flex flex-col gap-5">
              <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 text-sm font-medium">{copy.imports.mode}</legend>
                <RadioGroup
                  value={mode}
                  onValueChange={(v) => setMode(v as Mode)}
                  className="flex flex-col gap-1.5"
                >
                  {(['upsert', 'add', 'replace'] as const).map((m) => (
                    <div key={m} className="flex items-center gap-2">
                      <RadioGroupItem value={m} id={`mode-${m}`} />
                      <Label htmlFor={`mode-${m}`} className="font-normal">
                        {copy.imports.modes[m]}{' '}
                        <span className="text-fg-subtle">{copy.imports.modeHelp[m]}</span>
                      </Label>
                    </div>
                  ))}
                </RadioGroup>
              </fieldset>

              <div className="flex flex-wrap items-center gap-2" aria-live="polite">
                {Object.entries(summary)
                  .filter(([, n]) => n > 0)
                  .map(([k, n]) => (
                    <Badge
                      key={k}
                      variant={k === 'delete' ? 'destructive' : (STATUS_VARIANT[k] ?? 'neutral')}
                    >
                      {n} {copy.imports.summary[k]}
                    </Badge>
                  ))}
                {preview.isFetching && (
                  <Loader2 className="size-4 animate-spin text-fg-subtle" aria-hidden />
                )}
              </div>

              {p.unknown.length > 0 && (
                <section className="rounded-lg bg-surface-2 p-4">
                  <h3 className="font-medium text-fg">{copy.imports.unknownTitle}</h3>
                  <p className="mb-3 text-[13px] text-fg-muted">{copy.imports.unknownIntro}</p>
                  <ul className="flex flex-col gap-2">
                    {p.unknown.map((u) => (
                      <li
                        key={`${u.kind}-${u.value}`}
                        className="flex flex-wrap items-center gap-3"
                      >
                        <span className="min-w-40 text-fg-muted">{u.column}</span>
                        <span className="min-w-40 font-medium">{u.value}</span>
                        <Select
                          value={u.resolution || undefined}
                          onValueChange={(v) =>
                            setResolutions({
                              ...resolutions,
                              [u.kind]: { ...(resolutions[u.kind] ?? {}), [u.value]: v },
                            })
                          }
                        >
                          <SelectTrigger
                            size="sm"
                            className="w-72"
                            aria-label={`${u.column}: ${u.value}`}
                          >
                            <SelectValue placeholder={copy.imports.decide} />
                          </SelectTrigger>
                          <SelectContent>
                            {u.creatable && (
                              <SelectItem value="create">
                                {copy.imports.createNew(u.value)}
                              </SelectItem>
                            )}
                            {u.suggestions.map((sg) => (
                              <SelectItem key={String(sg.id)} value={String(sg.id)}>
                                {copy.imports.mapTo(String(sg.label))}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <div className="flex flex-wrap items-center gap-4">
                <div className="flex items-center gap-2">
                  <Switch
                    id="only-problems"
                    checked={onlyProblems}
                    onCheckedChange={setOnlyProblems}
                  />
                  <Label htmlFor="only-problems" className="font-normal">
                    {copy.imports.onlyProblems}
                  </Label>
                </div>
                {(summary.error ?? 0) > 0 && (
                  <div className="flex items-center gap-2">
                    <Switch id="skip-errors" checked={skipErrors} onCheckedChange={setSkipErrors} />
                    <Label htmlFor="skip-errors" className="font-normal">
                      {copy.imports.skipErrors}
                    </Label>
                  </div>
                )}
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border-strong text-left text-fg-muted">
                      <th className="py-2 pr-2 font-medium">{copy.imports.row}</th>
                      <th className="py-2 pr-2 font-medium" />
                      {mappedCols.map((c) => (
                        <th key={c.idx} className="py-2 pr-2 font-medium whitespace-nowrap">
                          {columnLabel[c.key] ?? c.key}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {keyedRows.slice(0, shown).map((r) => (
                      <tr key={r.index} className="border-b border-border align-top">
                        <td className="py-1.5 pr-2 text-fg-subtle tabular">{r.index + 2}</td>
                        <td className="py-1.5 pr-2">
                          <Badge variant={STATUS_VARIANT[r.status] ?? 'neutral'}>
                            {copy.imports.status[r.status] ?? r.status}
                          </Badge>
                          {r.errors._ && (
                            <p className="mt-1 max-w-56 text-xs text-clash-text">{r.errors._}</p>
                          )}
                          {r.warnings.map((w) => (
                            <div key={w} className="mt-1 max-w-64 text-xs text-warning-text">
                              {w}
                              {r.similar.length > 0 && (
                                <Select
                                  value={
                                    rowMatches[String(r.index)]
                                      ? String(rowMatches[String(r.index)])
                                      : 'new'
                                  }
                                  onValueChange={(v) => {
                                    const next = { ...rowMatches }
                                    if (v === 'new') delete next[String(r.index)]
                                    else next[String(r.index)] = Number(v)
                                    setRowMatches(next)
                                  }}
                                >
                                  <SelectTrigger size="sm" className="mt-1 w-60" aria-label={w}>
                                    <SelectValue />
                                  </SelectTrigger>
                                  <SelectContent>
                                    <SelectItem value="new">{copy.imports.lookalikeNew}</SelectItem>
                                    {r.similar.map((s) => (
                                      <SelectItem key={String(s.id)} value={String(s.id)}>
                                        {copy.imports.lookalike}: {String(s.label)}
                                      </SelectItem>
                                    ))}
                                  </SelectContent>
                                </Select>
                              )}
                            </div>
                          ))}
                        </td>
                        {mappedCols.map((c) => {
                          const err = r.errors[c.key]
                          return (
                            <td key={c.idx} className="py-1 pr-2">
                              <input
                                className={cn(
                                  'h-8 w-full min-w-24 rounded-sm border px-2 text-sm',
                                  err
                                    ? 'border-clash bg-clash-tint'
                                    : 'border-transparent bg-transparent hover:border-input',
                                )}
                                readOnly={c.idx >= headers.length}
                                value={sentRows[r.index]?.[c.idx] ?? ''}
                                aria-label={`${copy.imports.editCell}: ${columnLabel[c.key]}, ${copy.imports.row} ${r.index + 2}`}
                                aria-invalid={err ? true : undefined}
                                title={err}
                                onChange={(e) => setCell(r.index, c.idx, e.target.value)}
                              />
                              {err && <p className="text-xs text-clash-text">{err}</p>}
                            </td>
                          )
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {keyedRows.length > shown && (
                  <Button variant="outline" className="mt-3" onClick={() => setShown(shown + PAGE)}>
                    {copy.audit.loadMore}
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>

        <DialogFooter className="items-center">
          {preview.error && (
            <span className="mr-auto text-clash-text">{errorMessage(preview.error)}</span>
          )}
          {step === 'review' && toImport === 0 && !(summary.delete ?? 0) && (
            <span className="mr-auto text-fg-muted">{copy.imports.nothingToDo}</span>
          )}
          {step !== 'source' && (
            <Button
              variant="outline"
              onClick={() => setStep(step === 'review' ? 'columns' : 'source')}
            >
              {copy.common.back}
            </Button>
          )}
          {step === 'columns' && (
            <Button disabled={!p || p.missing_columns.length > 0} onClick={() => setStep('review')}>
              {copy.common.next}
            </Button>
          )}
          {step === 'review' && (
            <Button disabled={blocked || commit.isPending} onClick={doCommit}>
              {copy.imports.commit(toImport + (summary.delete ?? 0))}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
