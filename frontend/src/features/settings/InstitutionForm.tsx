/**
 * Institution details printed on every page: header lines, department, logo, signatory lines,
 * printed title format. Used by the setup wizard (step 2) and Settings > Institution.
 * Depends on: useSettings, LinesEditor, Field, domain helper `printedTitle` below.
 */
import { ImagePlus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { Field } from '@/components/common/Field'
import { LinesEditor } from '@/components/common/LinesEditor'
import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { useSettings, useUpdateSettings } from './useSettings'

const MAX_LOGO = 500 * 1024

export function printedTitle(
  fmt: string,
  term?: { start_month: number; start_year: number; end_month: number; end_year: number } | null,
) {
  const t = term ?? {
    start_month: 7,
    start_year: new Date().getFullYear(),
    end_month: 12,
    end_year: new Date().getFullYear(),
  }
  const m = (n: number) => copy.terms.months[n - 1].toUpperCase()
  return fmt
    .replace('{START_MONTH}', m(t.start_month))
    .replace('{START_YEAR}', String(t.start_year))
    .replace('{END_MONTH}', m(t.end_month))
    .replace('{END_YEAR}', String(t.end_year))
}

export function InstitutionForm({
  mode,
  onSaved,
  term,
}: {
  mode: 'wizard' | 'settings'
  onSaved?: () => void
  term?: { start_month: number; start_year: number; end_month: number; end_year: number } | null
}) {
  const { data, isLoading, error, refetch } = useSettings()
  const update = useUpdateSettings()
  const [appName, setAppName] = useState('')
  const [header, setHeader] = useState<string[]>([])
  const [dept, setDept] = useState('')
  const [logo, setLogo] = useState<string | null>(null)
  const [signatory, setSignatory] = useState<string[]>([])
  const [titleFormat, setTitleFormat] = useState('')
  const [logoError, setLogoError] = useState('')

  useEffect(() => {
    if (!data) return
    setAppName(data.app_name)
    setHeader(data.header_lines)
    setDept(data.department_name)
    setLogo(data.logo_data_url ?? null)
    setSignatory(data.signatory_lines)
    setTitleFormat(data.title_format)
  }, [data])

  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />

  const pickLogo = (file: File | undefined) => {
    setLogoError('')
    if (!file) return
    if (!['image/png', 'image/jpeg'].includes(file.type))
      return setLogoError(copy.institution.logoWrongType)
    if (file.size > MAX_LOGO) return setLogoError(copy.institution.logoTooBig)
    const reader = new FileReader()
    reader.onload = () => setLogo(String(reader.result))
    reader.readAsDataURL(file)
  }

  const save = (e: React.FormEvent) => {
    e.preventDefault()
    update.mutate(
      {
        rev: data.rev,
        app_name: mode === 'settings' ? appName.trim() || 'Saarini' : undefined,
        header_lines: header,
        department_name: dept.trim(),
        logo_data_url: logo,
        signatory_lines: signatory,
        title_format: titleFormat.trim() || data.title_format,
      },
      {
        onSuccess: () => {
          if (mode === 'settings') toast.success(copy.common.saved)
          onSaved?.()
        },
        onError: (err) => toast.error(errorMessage(err)),
      },
    )
  }

  const lines = header.filter((l) => l.trim())
  return (
    <form onSubmit={save} className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_minmax(0,420px)]">
      <fieldset className="flex min-w-0 flex-col gap-5">
        {mode === 'settings' && (
          <Field label={copy.institution.appName} help={copy.institution.appNameHelp}>
            <Input value={appName} onChange={(e) => setAppName(e.target.value)} maxLength={80} />
          </Field>
        )}
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-fg">{copy.institution.headerLines}</span>
          <p className="text-[13px] text-fg-subtle">{copy.institution.headerLinesHelp}</p>
          <LinesEditor
            value={header}
            onChange={setHeader}
            addLabel={copy.institution.addLine}
            ariaLabel={copy.institution.headerLines}
          />
        </div>
        <Field label={copy.institution.department} optional>
          <Input value={dept} onChange={(e) => setDept(e.target.value)} maxLength={200} />
        </Field>
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-fg">
            {copy.institution.logo} <span className="font-normal text-fg-subtle">(optional)</span>
          </span>
          <p className="text-[13px] text-fg-subtle">{copy.institution.logoHelp}</p>
          <div className="flex items-center gap-3">
            {logo && (
              <img src={logo} alt="" className="h-14 w-auto rounded-md border bg-surface p-1" />
            )}
            <Button type="button" variant="outline" size="sm" asChild>
              <label className="cursor-pointer">
                <ImagePlus />
                {copy.institution.chooseLogo}
                <input
                  type="file"
                  accept="image/png,image/jpeg"
                  className="sr-only"
                  onChange={(e) => pickLogo(e.target.files?.[0])}
                />
              </label>
            </Button>
            {logo && (
              <Button type="button" variant="subtle" size="sm" onClick={() => setLogo(null)}>
                <Trash2 />
                {copy.institution.removeLogo}
              </Button>
            )}
          </div>
          {logoError && (
            <p role="alert" className="text-[13px] text-clash-text">
              {logoError}
            </p>
          )}
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-fg">{copy.institution.signatory}</span>
          <p className="text-[13px] text-fg-subtle">{copy.institution.signatoryHelp}</p>
          <LinesEditor
            value={signatory}
            onChange={setSignatory}
            max={8}
            addLabel={copy.institution.addLine}
            ariaLabel={copy.institution.signatory}
          />
        </div>
        <Field label={copy.institution.titleFormat} help={copy.institution.titleFormatHelp}>
          <Input
            value={titleFormat}
            onChange={(e) => setTitleFormat(e.target.value)}
            maxLength={200}
          />
        </Field>
        <div className="flex gap-2">
          <Button type="submit" disabled={update.isPending}>
            {update.isPending
              ? copy.common.saving
              : mode === 'wizard'
                ? copy.setup.saveAndContinue
                : copy.common.save}
          </Button>
        </div>
      </fieldset>

      <aside aria-label={copy.institution.preview} className="flex min-w-0 flex-col gap-2">
        <span className="text-sm font-medium text-fg-muted">{copy.institution.preview}</span>
        <div className="rounded-lg border border-border-strong bg-surface p-4 text-center text-fg">
          {logo && <img src={logo} alt="" className="mx-auto mb-2 h-10 w-auto" />}
          {lines.map((l, i) => (
            <div key={i} className={i === 0 ? 'text-[15px] font-bold' : 'text-[13px] font-bold'}>
              {l}
            </div>
          ))}
          {dept.trim() && <div className="text-[13px]">{dept}</div>}
          <div className="mt-1 text-[13px] font-semibold">
            {printedTitle(titleFormat || data.title_format, term)}
          </div>
          <div
            className="mt-3 grid grid-cols-6 gap-px rounded-sm bg-border-strong p-px"
            aria-hidden
          >
            {Array.from({ length: 18 }).map((_, i) => (
              <div key={i} className="h-3 bg-surface" />
            ))}
          </div>
          <div className="mt-3 flex flex-col items-end text-[12px]">
            {signatory
              .filter((l) => l.trim())
              .map((l, i) => (
                <span key={i}>{l}</span>
              ))}
          </div>
        </div>
      </aside>
    </form>
  )
}
