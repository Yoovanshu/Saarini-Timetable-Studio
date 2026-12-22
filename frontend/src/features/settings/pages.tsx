/**
 * Settings sections that wrap shared forms: Institution, Term and teaching days, Time grid,
 * Appearance, About. Heavier sections (Lists, Backups, Audit) have their own files.
 */
import { CalendarPlus, Download } from 'lucide-react'
import { toast } from 'sonner'

import { EmptyState } from '@/components/common/EmptyState'
import { Panel } from '@/components/common/Panel'
import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { useCurrentTerm } from '@/lib/term-store'

import { InstitutionForm } from './InstitutionForm'
import { TermForm } from './TermForm'
import { TermsPanel } from './TermsPanel'
import { TimeGridEditor } from './TimeGridEditor'
import { useSettings, useSystemInfo, useUpdateSettings } from './useSettings'

export function InstitutionSettings() {
  const { term } = useCurrentTerm()
  return (
    <Panel title={copy.settings.sections.institution}>
      <InstitutionForm mode="settings" term={term} />
    </Panel>
  )
}

function NoTerm() {
  return <EmptyState icon={CalendarPlus} title={copy.topbar.noTerm} body={copy.settings.noTerm} />
}

export function TermSettings() {
  const { term, isLoading } = useCurrentTerm()
  if (isLoading) return <Loading />
  return (
    <div className="flex flex-col gap-6">
      <TermsPanel />
      <Panel title={copy.settings.sections.term}>
        {term ? (
          <TermForm key={term.id} term={term} mode="settings" />
        ) : (
          <TermForm term={null} mode="settings" />
        )}
      </Panel>
    </div>
  )
}

export function TimeGridSettings() {
  const { term, isLoading } = useCurrentTerm()
  if (isLoading) return <Loading />
  return (
    <Panel title={copy.settings.sections.timeGrid} description={term?.name}>
      {term ? <TimeGridEditor key={term.id} termId={term.id} mode="settings" /> : <NoTerm />}
    </Panel>
  )
}

export function AppearanceSettings() {
  const { data, isLoading, error, refetch } = useSettings()
  const update = useUpdateSettings()
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />
  const change = (patch: { density?: 'comfortable' | 'compact'; time_format?: '24h' | '12h' }) =>
    update.mutate(
      { rev: data.rev, ...patch },
      {
        onSuccess: () => toast.success(copy.common.saved),
        onError: (e) => toast.error(errorMessage(e)),
      },
    )
  const choice = (
    name: string,
    value: string,
    options: [string, string][],
    onChange: (v: string) => void,
    help?: string,
  ) => (
    <fieldset className="flex flex-col gap-2" disabled={update.isPending}>
      <legend className="mb-1 text-sm font-medium text-fg">{name}</legend>
      <RadioGroup value={value} onValueChange={onChange} className="flex flex-col gap-2">
        {options.map(([v, label]) => (
          <div key={v} className="flex items-center gap-2">
            <RadioGroupItem value={v} id={`${name}-${v}`} />
            <Label htmlFor={`${name}-${v}`} className="font-normal">
              {label}
            </Label>
          </div>
        ))}
      </RadioGroup>
      {help && <p className="text-[13px] text-fg-subtle">{help}</p>}
    </fieldset>
  )
  return (
    <Panel title={copy.appearance.title}>
      <div className="flex flex-col gap-8">
        {choice(
          copy.appearance.density,
          data.density,
          [
            ['comfortable', copy.appearance.comfortable],
            ['compact', copy.appearance.compact],
          ],
          (v) => change({ density: v as 'comfortable' | 'compact' }),
          copy.appearance.densityHelp,
        )}
        {choice(
          copy.appearance.timeFormat,
          data.time_format,
          [
            ['24h', copy.appearance.h24],
            ['12h', copy.appearance.h12],
          ],
          (v) => change({ time_format: v as '24h' | '12h' }),
        )}
      </div>
    </Panel>
  )
}

export function AboutSettings() {
  const { data, isLoading, error, refetch } = useSystemInfo()
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />
  return (
    <Panel title={copy.about.title}>
      <dl className="grid max-w-2xl grid-cols-[max-content_1fr] gap-x-6 gap-y-2">
        <dt className="text-fg-muted">{copy.about.version}</dt>
        <dd className="tabular">{data.version}</dd>
        <dt className="text-fg-muted">{copy.backups.dataFolder}</dt>
        <dd className="break-all">{data.data_dir}</dd>
        <dt className="text-fg-muted">{copy.about.platform}</dt>
        <dd>{data.platform}</dd>
      </dl>
      <p className="mt-6 max-w-2xl text-fg-muted">{copy.about.body}</p>
      <p className="mt-2 text-[13px] text-fg-subtle">{copy.about.fonts}</p>
      <div className="mt-6 flex max-w-2xl flex-col gap-2">
        <Button variant="outline" className="w-fit" asChild>
          <a href="/api/system/diagnostics" download>
            <Download />
            {copy.about.diagnostics}
          </a>
        </Button>
        <p className="text-[13px] text-fg-muted">{copy.about.diagnosticsHelp}</p>
      </div>
    </Panel>
  )
}
