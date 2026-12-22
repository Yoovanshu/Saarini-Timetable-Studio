/**
 * Client-side time grid helpers for instant feedback while editing (the server re-validates).
 * Mirrors backend/saarini/domain/timegrid.py.
 */
export type PeriodDraft = { label: string; start: string; end: string }
export type BoundaryKind = 'none' | 'soft' | 'hard'

export function toMinutes(v: string): number | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(v.trim())
  if (!m) return null
  const h = Number(m[1])
  const min = Number(m[2])
  return h < 24 && min < 60 ? h * 60 + min : null
}

export function fmtTime(minutes: number, format: '24h' | '12h' = '24h'): string {
  const h = Math.floor(minutes / 60)
  const m = String(minutes % 60).padStart(2, '0')
  if (format === '24h') return `${String(h).padStart(2, '0')}:${m}`
  const suffix = h >= 12 ? 'pm' : 'am'
  return `${((h + 11) % 12) + 1}:${m} ${suffix}`
}

export type PeriodIssue = {
  row: number
  field: 'start' | 'end'
  kind: 'invalid' | 'order' | 'overlap'
}

export function checkPeriods(rows: PeriodDraft[]): PeriodIssue[] {
  const issues: PeriodIssue[] = []
  let prevEnd: number | null = null
  rows.forEach((r, i) => {
    const s = toMinutes(r.start)
    const e = toMinutes(r.end)
    if (s === null) issues.push({ row: i, field: 'start', kind: 'invalid' })
    if (e === null) issues.push({ row: i, field: 'end', kind: 'invalid' })
    if (s !== null && e !== null && e <= s) issues.push({ row: i, field: 'end', kind: 'order' })
    if (s !== null && prevEnd !== null && s < prevEnd)
      issues.push({ row: i, field: 'start', kind: 'overlap' })
    if (e !== null) prevEnd = e
  })
  return issues
}

export function boundaryKind(gap: number, shortBreakMax: number): BoundaryKind {
  if (gap <= 0) return 'none'
  return gap <= shortBreakMax ? 'soft' : 'hard'
}
