/**
 * Reports (spec 11.4): teacher workload, hall use (heatmap with busiest times), class days,
 * preference satisfaction (senior faculty first) and "What changed" between two timetables.
 * Depends on: features/reports/api, features/timetable/{api,CompareDialog}.
 */
import { BarChart3 } from 'lucide-react'
import { useState } from 'react'

import { EmptyState } from '@/components/common/EmptyState'
import { PageHeader } from '@/components/common/PageHeader'
import { Panel } from '@/components/common/Panel'
import { ErrorState, Loading } from '@/components/common/States'
import { Badge } from '@/components/ui/badge'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useTimeTemplate } from '@/features/settings/useTermApi'
import { ChangesList, VersionPair } from '@/features/timetable/CompareDialog'
import { useVersions } from '@/features/timetable/api'
import { copy } from '@/lib/copy'
import { useCurrentTerm } from '@/lib/term-store'
import { cn } from '@/lib/utils'

import { useClassLoad, usePreferences, useUtilisation, useWorkload } from './api'

const DAYS = copy.terms.daysShort

function Workload({ version }: { version: number }) {
  const { data, isLoading, error } = useWorkload(version)
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} />
  const top = Math.max(1, ...data.map((r) => r.max_week ?? r.periods))
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-left">
        <thead className="border-b border-border text-[13px] text-fg-muted">
          <tr>
            <th className="py-2 pr-3 font-medium">{copy.reports.teacher}</th>
            <th className="py-2 pr-3 font-medium">{copy.reports.periods}</th>
            <th className="py-2 pr-3 text-right font-medium">{copy.reports.sessions}</th>
            <th className="py-2 pr-3 text-right font-medium">{copy.reports.days}</th>
            <th className="py-2 text-right font-medium">{copy.reports.busiestDay}</th>
          </tr>
        </thead>
        <tbody>
          {data.map((r) => {
            const over = r.max_week != null && r.periods > r.max_week
            return (
              <tr key={r.teacher_id} className="border-b border-border">
                <td className="py-2 pr-3">{r.name}</td>
                <td className="py-2 pr-3">
                  <div className="flex items-center gap-3">
                    <div
                      className="h-2 w-40 overflow-hidden rounded-full bg-surface-3"
                      role="img"
                      aria-label={copy.reports.load(r.periods, r.max_week)}
                    >
                      <div
                        className={cn('h-full', over ? 'bg-clash' : 'bg-primary')}
                        style={{ width: `${Math.min(100, (r.periods / top) * 100)}%` }}
                      />
                    </div>
                    <span className="tabular">{copy.reports.load(r.periods, r.max_week)}</span>
                    {over && <Badge variant="destructive">{copy.reports.overLimit}</Badge>}
                  </div>
                </td>
                <td className="py-2 pr-3 text-right tabular">{r.sessions}</td>
                <td className="py-2 pr-3 text-right tabular">{r.days}</td>
                <td className="py-2 text-right tabular">{r.busiest_day}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Utilisation({ version }: { version: number }) {
  const { term } = useCurrentTerm()
  const tmpl = useTimeTemplate(term?.id)
  const { data, isLoading, error } = useUtilisation(version)
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} />
  const busy = new Map(data.busy.map(([d, p, n]) => [`${d}-${p}`, n]))
  const labelOf = (p: number) => data.period_labels[p] ?? `P${p}`
  return (
    <div className="flex flex-col gap-6">
      <p className="font-medium text-ink">{copy.reports.overall(data.overall_percent)}</p>
      <section aria-labelledby="heat">
        <h3 id="heat" className="text-sm font-medium text-ink">
          {copy.reports.heatmapLabel}
        </h3>
        <p className="mb-2 text-xs text-fg-muted">{copy.reports.heatmapHelp}</p>
        <div
          role="group"
          aria-label={copy.reports.heatmapLabel}
          className="inline-grid gap-0.5 text-xs"
          style={{ gridTemplateColumns: `56px repeat(${data.periods.length}, 56px)` }}
        >
          <span />
          {data.periods.map((p) => (
            <span key={p} className="text-center text-fg-muted">
              {labelOf(p)}
            </span>
          ))}
          {data.days.flatMap((d) => [
            <span key={`l${d}`} className="self-center text-fg-muted">
              {DAYS[d]}
            </span>,
            ...data.periods.map((p) => {
              const n = busy.get(`${d}-${p}`) ?? 0
              const pct = data.hall_count ? Math.round((n / data.hall_count) * 100) : 0
              return (
                <span
                  key={`${d}-${p}`}
                  title={`${DAYS[d]} ${labelOf(p)}: ${n} of ${data.hall_count}`}
                  className="grid h-8 place-items-center rounded-sm tabular text-ink"
                  style={{
                    backgroundColor: `color-mix(in oklch, var(--primary) ${Math.round(pct * 0.6)}%, var(--surface-2))`,
                  }}
                >
                  {n}
                </span>
              )
            }),
          ])}
        </div>
        {tmpl.data && <p className="sr-only">{copy.reports.heatmapHelp}</p>}
      </section>
      <section>
        <h3 className="mb-1.5 text-sm font-medium text-ink">{copy.reports.peak}</h3>
        <ul className="flex flex-col gap-1 text-[13px] text-fg">
          {data.peak.map(([d, p, n]) => (
            <li key={`${d}-${p}`}>
              {copy.reports.peakItem(`${DAYS[d]} ${labelOf(p)}`, n, data.hall_count)}
            </li>
          ))}
        </ul>
      </section>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[480px] text-left">
          <thead className="border-b border-border text-[13px] text-fg-muted">
            <tr>
              <th className="py-2 pr-3 font-medium">{copy.reports.hall}</th>
              <th className="py-2 pr-3 text-right font-medium">{copy.reports.seats}</th>
              <th className="py-2 font-medium">{copy.reports.use}</th>
            </tr>
          </thead>
          <tbody>
            {data.halls.map((h) => (
              <tr key={h.hall_id} className="border-b border-border">
                <td className="py-2 pr-3">{h.name}</td>
                <td className="py-2 pr-3 text-right tabular">{h.seats}</td>
                <td className="py-2">
                  <div className="flex items-center gap-3">
                    <div
                      className="h-2 w-40 overflow-hidden rounded-full bg-surface-3"
                      role="img"
                      aria-label={`${h.percent}%`}
                    >
                      <div className="h-full bg-primary" style={{ width: `${h.percent}%` }} />
                    </div>
                    <span className="tabular">
                      {h.used} / {h.available} ({h.percent}%)
                    </span>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function ClassDays({ version }: { version: number }) {
  const { term } = useCurrentTerm()
  const { data, isLoading, error } = useClassLoad(version)
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} />
  const days = term?.teaching_days ?? [0, 1, 2, 3, 4]
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px] text-left">
        <thead className="border-b border-border text-[13px] text-fg-muted">
          <tr>
            <th className="py-2 pr-3 font-medium">{copy.reports.cls}</th>
            {days.map((d) => (
              <th key={d} className="py-2 pr-3 text-right font-medium">
                {DAYS[d]}
              </th>
            ))}
            <th className="py-2 text-right font-medium">{copy.reports.week}</th>
          </tr>
        </thead>
        <tbody>
          {data.map((r) => (
            <tr key={r.cohort_id} className="border-b border-border">
              <td className="py-2 pr-3">{r.name}</td>
              {days.map((d) => (
                <td key={d} className="py-2 pr-3 text-right tabular">
                  {r.per_day[String(d)] ?? 0}
                </td>
              ))}
              <td className="py-2 text-right tabular">
                {r.week_max} / {r.available}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Preferences({ version }: { version: number }) {
  const { data, isLoading, error } = usePreferences(version)
  if (isLoading) return <Loading />
  if (error || !data) return <ErrorState error={error} />
  const sorted = [...data].sort(
    (a, b) =>
      Number(b.senior && b.percent < 100) - Number(a.senior && a.percent < 100) ||
      a.percent - b.percent,
  )
  return (
    <div className="overflow-x-auto">
      <p className="mb-2 text-[13px] text-fg-muted">{copy.reports.seniorHelp}</p>
      <table className="w-full min-w-[560px] text-left">
        <thead className="border-b border-border text-[13px] text-fg-muted">
          <tr>
            <th className="py-2 pr-3 font-medium">{copy.reports.teacher}</th>
            <th className="py-2 pr-3 text-right font-medium">{copy.reports.marked}</th>
            <th className="py-2 pr-3 text-right font-medium">{copy.reports.met}</th>
            <th className="py-2 pr-3 text-right font-medium">{copy.reports.avoided}</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => (
            <tr key={r.teacher_id} className="border-b border-border">
              <td className="py-2 pr-3">
                {r.name}
                {r.senior && (
                  <Badge variant="pinned" className="ml-2">
                    {copy.reports.senior}
                  </Badge>
                )}
              </td>
              <td className="py-2 pr-3 text-right tabular">{r.marked}</td>
              <td className="py-2 pr-3 text-right tabular">
                {r.met} ({copy.reports.percentMet(r.percent)})
              </td>
              <td
                className={cn('py-2 pr-3 text-right tabular', r.avoided > 0 && 'text-warning-text')}
              >
                {r.avoided}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function ReportsPage() {
  const { term } = useCurrentTerm()
  const versions = useVersions(term?.id)
  const list = versions.data ?? []
  const [chosen, setChosen] = useState<number | null>(null)
  const version =
    list.find((v) => v.id === chosen) ??
    list.find((v) => v.status === 'published') ??
    list[list.length - 1]
  const [a, setA] = useState<number | null>(null)
  const [b, setB] = useState<number | null>(null)
  const earlier =
    a ??
    list.find((v) => v.id !== version?.id && v.status === 'published')?.id ??
    list.find((v) => v.id !== version?.id)?.id ??
    null
  const later = b ?? version?.id ?? null

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={copy.reports.title} description={copy.reports.intro} />
      {versions.isLoading ? (
        <Loading />
      ) : !version ? (
        <div className="rounded-xl bg-surface">
          <EmptyState icon={BarChart3} title={copy.reports.title} body={copy.reports.noVersion} />
        </div>
      ) : (
        <Tabs defaultValue="workload">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <TabsList>
              {Object.entries(copy.reports.tabs).map(([k, l]) => (
                <TabsTrigger key={k} value={k}>
                  {l}
                </TabsTrigger>
              ))}
            </TabsList>
            <div className="flex items-center gap-2">
              <Label htmlFor="rep-version" className="font-normal text-fg-muted">
                {copy.reports.version}
              </Label>
              <Select value={String(version.id)} onValueChange={(v) => setChosen(Number(v))}>
                <SelectTrigger id="rep-version" size="sm" className="w-52">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {list.map((v) => (
                    <SelectItem key={v.id} value={String(v.id)}>
                      {v.status === 'draft'
                        ? v.name
                        : `${v.name} (${copy.timetable.statuses[v.status]})`}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          <Panel className="mt-4">
            <TabsContent value="workload">
              <Workload version={version.id} />
            </TabsContent>
            <TabsContent value="utilisation">
              <Utilisation version={version.id} />
            </TabsContent>
            <TabsContent value="classLoad">
              <ClassDays version={version.id} />
            </TabsContent>
            <TabsContent value="preferences">
              <Preferences version={version.id} />
            </TabsContent>
            <TabsContent value="changes" className="flex flex-col gap-4">
              <VersionPair versions={list} a={earlier} b={later} onA={setA} onB={setB} />
              <ChangesList a={earlier} b={later} />
            </TabsContent>
          </Panel>
        </Tabs>
      )}
    </div>
  )
}
