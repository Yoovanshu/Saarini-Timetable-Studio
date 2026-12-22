/**
 * Turn thrown errors into the plain sentence to show, and copy server field errors onto forms.
 * Depends on: lib/api.ApiError, lib/copy, react-hook-form types.
 */
import type { FieldValues, Path, UseFormSetError } from 'react-hook-form'

import { ApiError } from './api'
import { copy } from './copy'

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409 && error.code === 'conflict') return copy.common.conflict
    if (error.status === 0) return copy.common.offline
    return error.message
  }
  return copy.common.unexpected
}

/** Show server field errors next to the matching inputs. Returns true if any were applied. */
export function applyFieldErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly string[],
): boolean {
  if (!(error instanceof ApiError)) return false
  let applied = false
  for (const [key, message] of Object.entries(error.fields)) {
    if (fields.includes(key)) {
      setError(key as Path<T>, { type: 'server', message })
      applied = true
    }
  }
  return applied
}
