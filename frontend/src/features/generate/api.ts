/**
 * Generation: start a job, follow it live (Server-Sent Events, falling back to polling),
 * stop it, the latest run for a term, and explanations for unplaced sessions.
 * Depends on: lib/api, TanStack Query, zustand (dialog state shared by Home, toolbar, panel).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { create } from 'zustand'

import { api, type Schemas, unwrap } from '@/lib/api'

export type Job = Schemas['JobOut']
export type JobIn = Schemas['JobIn']
export type Explanation = Schemas['ExplainOut']

type Preset = { mode?: JobIn['mode']; sessionIds?: number[]; target?: JobIn['target'] }
type GenerateState = {
  open: boolean
  preset: Preset
  jobId: number | null
  nonce: number // bumps on every open, so the dialog starts fresh
  openWith: (preset?: Preset) => void
  setJob: (id: number | null) => void
  close: () => void
}

export const useGenerateStore = create<GenerateState>((set, get) => ({
  open: false,
  preset: {},
  jobId: null,
  nonce: 0,
  openWith: (preset = {}) => set({ open: true, preset, jobId: null, nonce: get().nonce + 1 }),
  setJob: (jobId) => set({ jobId, open: true }),
  close: () => set({ open: false }),
}))

export function useStartJob() {
  return useMutation({
    mutationFn: (body: JobIn) => unwrap(api.POST('/api/solver/jobs', { body })),
  })
}

export function useCancelJob() {
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.POST('/api/solver/jobs/{job_id}/cancel', { params: { path: { job_id: id } } })),
  })
}

export function useLatestJob(termId: number | undefined) {
  return useQuery({
    queryKey: ['solver-latest', termId],
    queryFn: () =>
      unwrap(
        api.GET('/api/terms/{term_id}/solver/latest', {
          params: { path: { term_id: termId as number } },
        }),
      ),
    enabled: !!termId,
  })
}

const DONE = new Set(['done', 'stopped', 'failed'])

/** Live job state. When it finishes, timetable data is refreshed. */
export function useJobStream(jobId: number | null) {
  const qc = useQueryClient()
  const [job, setJob] = useState<Job | null>(null)
  useEffect(() => {
    if (!jobId) return
    let closed = false
    let timer: number | undefined
    const finish = (j: Job) => {
      if (!DONE.has(j.status)) return
      for (const k of ['versions', 'placements', 'issues', 'options', 'solver-latest', 'precheck'])
        void qc.invalidateQueries({ queryKey: [k] })
    }
    const poll = async () => {
      if (closed) return
      try {
        const j = await unwrap(
          api.GET('/api/solver/jobs/{job_id}', { params: { path: { job_id: jobId } } }),
        )
        setJob(j)
        if (DONE.has(j.status)) return finish(j)
      } catch {
        /* keep polling */
      }
      timer = window.setTimeout(() => void poll(), 1000)
    }
    const es = new EventSource(`/api/solver/jobs/${jobId}/events`)
    es.onmessage = (e) => {
      const j = JSON.parse(e.data) as Job
      setJob(j)
      if (DONE.has(j.status)) {
        es.close()
        finish(j)
      }
    }
    es.onerror = () => {
      es.close()
      void poll()
    }
    return () => {
      closed = true
      es.close()
      if (timer) window.clearTimeout(timer)
    }
  }, [jobId, qc])
  return jobId ? job : null
}

export function useExplain(
  versionId: number | undefined,
  sessionId: number | null,
  enabled = true,
) {
  return useQuery({
    queryKey: ['options', versionId, 'explain', sessionId],
    queryFn: () =>
      unwrap(
        api.GET('/api/versions/{version_id}/explain', {
          params: {
            path: { version_id: versionId as number },
            query: { session: sessionId as number },
          },
        }),
      ),
    enabled: enabled && !!versionId && !!sessionId,
  })
}
