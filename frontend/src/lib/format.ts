/** Date, time and size formatting for display (spec 20: DD MMM YYYY, 24h by default). */
import { format } from 'date-fns'

export function formatDate(value: string | Date): string {
  return format(new Date(value), 'dd MMM yyyy')
}

export function formatDateTime(value: string | Date, timeFormat: '24h' | '12h' = '24h'): string {
  return format(
    new Date(value),
    timeFormat === '24h' ? 'dd MMM yyyy, HH:mm' : 'dd MMM yyyy, h:mm a',
  )
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} bytes`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}
