/**
 * Settings > Backups and data: back up now, download, upload, restore (typed
 * confirmation), how many automatic backups to keep, where the data folder is.
 * Depends on: lib/api (/api/backups, /api/settings, /api/system/info).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Archive, Download, RotateCcw, Upload } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { Panel } from '@/components/common/Panel'
import { ErrorState, Loading } from '@/components/common/States'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { api, postForm, type Schemas, unwrap } from '@/lib/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { formatBytes, formatDateTime } from '@/lib/format'

import { useSettings, useSystemInfo, useUpdateSettings } from './useSettings'

type Backup = Schemas['BackupOut']

function KeepSetting() {
  const { data } = useSettings()
  const update = useUpdateSettings()
  const [keep, setKeep] = useState('')
  useEffect(() => {
    if (data) setKeep(String(data.backups_keep))
  }, [data])
  if (!data) return null
  const n = Number(keep)
  const valid = Number.isInteger(n) && n >= 5 && n <= 365
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor="keep">{copy.backups.keep}</Label>
      <div className="flex items-center gap-2">
        <Input
          id="keep"
          type="number"
          min={5}
          max={365}
          className="w-24"
          value={keep}
          onChange={(e) => setKeep(e.target.value)}
        />
        <Button
          variant="outline"
          size="sm"
          disabled={!valid || n === data.backups_keep || update.isPending}
          onClick={() =>
            update.mutate(
              { rev: data.rev, backups_keep: n },
              {
                onSuccess: () => toast.success(copy.common.saved),
                onError: (e) => toast.error(errorMessage(e)),
              },
            )
          }
        >
          {copy.common.save}
        </Button>
      </div>
      <p className="text-[13px] text-fg-subtle">{copy.backups.keepHelp}</p>
    </div>
  )
}

export function BackupsSettings() {
  const qc = useQueryClient()
  const info = useSystemInfo()
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['backups'],
    queryFn: () => unwrap(api.GET('/api/backups')),
  })
  const [restoring, setRestoring] = useState<Backup | null>(null)

  const backUp = useMutation({
    mutationFn: () => unwrap(api.POST('/api/backups')),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['backups'] })
      toast.success(copy.backups.backedUp)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const upload = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData()
      form.append('file', file)
      return postForm<Backup>('/api/backups/upload', form)
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['backups'] })
      toast.success(copy.backups.uploaded)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const restore = useMutation({
    mutationFn: (b: Backup) =>
      unwrap(
        api.POST('/api/backups/{name}/restore', {
          params: { path: { name: b.name } },
          body: { confirm: 'RESTORE' },
        }),
      ),
    onSuccess: () => {
      setRestoring(null)
      toast.success(copy.backups.restored)
      // Everything on screen may be out of date: reload the app from the start, after a moment so
      // the "restored" message can be read.
      window.setTimeout(() => window.location.assign('/'), 1200)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  return (
    <div className="flex flex-col gap-6">
      <Panel
        title={copy.backups.title}
        description={copy.backups.intro}
        actions={
          <>
            <Button variant="outline" asChild>
              <label className="cursor-pointer">
                <Upload />
                {copy.backups.upload}
                <input
                  type="file"
                  accept=".db"
                  className="sr-only"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) upload.mutate(f)
                    e.target.value = ''
                  }}
                />
              </label>
            </Button>
            <Button onClick={() => backUp.mutate()} disabled={backUp.isPending}>
              <Archive />
              {copy.backups.backUpNow}
            </Button>
          </>
        }
      >
        {isLoading ? (
          <Loading />
        ) : error || !data ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : data.length === 0 ? (
          <EmptyState icon={Archive} title={copy.backups.empty} />
        ) : (
          <div className="max-h-[480px] overflow-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-surface">
                <tr className="border-b border-border-strong text-left text-fg-muted">
                  <th className="py-2 pr-3 font-medium">{copy.backups.when}</th>
                  <th className="py-2 pr-3 font-medium">{copy.backups.reason}</th>
                  <th className="py-2 pr-3 font-medium">{copy.backups.size}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.map((b) => (
                  <tr key={b.name} className="border-b border-border">
                    <td className="py-2 pr-3 tabular">{formatDateTime(b.created)}</td>
                    <td className="py-2 pr-3">{copy.backups.reasons[b.reason] ?? b.reason}</td>
                    <td className="py-2 pr-3 text-fg-muted tabular">{formatBytes(b.size_bytes)}</td>
                    <td className="py-2 text-right whitespace-nowrap">
                      <Button variant="ghost" size="sm" asChild>
                        <a href={`/api/backups/${encodeURIComponent(b.name)}/download`} download>
                          <Download />
                          {copy.backups.download}
                        </a>
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => setRestoring(b)}>
                        <RotateCcw />
                        {copy.backups.restore}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <Panel title={copy.backups.dataFolder} description={copy.backups.dataFolderHelp}>
        <p className="mb-6 rounded-md bg-surface-2 px-3 py-2 break-all text-fg tabular">
          {info.data?.data_dir ?? '…'}
        </p>
        <KeepSetting />
      </Panel>
      <ConfirmDialog
        open={!!restoring}
        onOpenChange={(o) => !o && setRestoring(null)}
        title={copy.backups.restoreTitle}
        body={restoring ? copy.backups.restoreBody(formatDateTime(restoring.created)) : ''}
        actionLabel={copy.backups.restoreAction}
        destructive
        typeToConfirm="RESTORE"
        typeLabel={copy.backups.restoreConfirmLabel}
        busy={restore.isPending}
        onConfirm={() => restoring && restore.mutate(restoring)}
      />
    </div>
  )
}
