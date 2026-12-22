/**
 * Typed API client (openapi-fetch + types generated from the FastAPI schema).
 * - `unwrap()` turns error responses into ApiError with the server's plain-language message.
 * Depends on: openapi-fetch, ./api-schema (run `npm run api:types` after backend changes).
 */
import createClient from 'openapi-fetch'

import type { components, paths } from './api-schema'

export type Schemas = components['schemas']

export const api = createClient<paths>({ baseUrl: '', credentials: 'same-origin' })

export class ApiError extends Error {
  status: number
  code: string
  fields: Record<string, string>
  constructor(status: number, code: string, message: string, fields: Record<string, string> = {}) {
    super(message)
    this.status = status
    this.code = code
    this.fields = fields
  }
}

type ErrorBody = { code?: string; message?: string; fields?: Record<string, string> }

/** Await an openapi-fetch call and return its data, or throw ApiError. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result
  try {
    result = await call
  } catch {
    throw new ApiError(0, 'offline', 'Saarini is not responding. Check that it is still running.')
  }
  const { data, error, response } = result
  if (response.ok) return data as T
  const body = (error ?? {}) as ErrorBody
  throw new ApiError(
    response.status,
    body.code ?? `http_${response.status}`,
    body.message ?? `Something went wrong (error ${response.status}). Try again.`,
    body.fields ?? {},
  )
}

/** Plain fetch for endpoints outside the typed client (file uploads, downloads). */
export async function postForm<T>(url: string, form: FormData): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, {
      method: 'POST',
      body: form,
      credentials: 'same-origin',
    })
  } catch {
    throw new ApiError(0, 'offline', 'Saarini is not responding. Check that it is still running.')
  }
  const body = (await response.json().catch(() => ({}))) as ErrorBody & T
  if (!response.ok) {
    throw new ApiError(
      response.status,
      body.code ?? `http_${response.status}`,
      body.message ?? `Something went wrong (error ${response.status}).`,
      body.fields ?? {},
    )
  }
  return body as T
}

/** POST JSON and save the file the server sends back (exports). Returns the file name. */
export async function downloadPost(url: string, body: unknown): Promise<string> {
  let response: Response
  try {
    response = await fetch(url, {
      method: 'POST',
      body: JSON.stringify(body),
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
    })
  } catch {
    throw new ApiError(0, 'offline', 'Saarini is not responding. Check that it is still running.')
  }
  if (!response.ok) {
    const err = (await response.json().catch(() => ({}))) as ErrorBody
    throw new ApiError(
      response.status,
      err.code ?? `http_${response.status}`,
      err.message ?? `Something went wrong (error ${response.status}).`,
      err.fields ?? {},
    )
  }
  const name =
    /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1] ?? 'timetable'
  const href = URL.createObjectURL(await response.blob())
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(href), 10_000)
  return name
}

/** POST a form (a file) and save the file the server sends back. Returns the reply headers, so
 * the caller can read the counts in them. Nothing is kept in the browser. */
export async function downloadForm(url: string, form: FormData): Promise<Headers> {
  let response: Response
  try {
    response = await fetch(url, { method: 'POST', body: form, credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, 'offline', 'Saarini is not responding. Check that it is still running.')
  }
  if (!response.ok) {
    const err = (await response.json().catch(() => ({}))) as ErrorBody
    throw new ApiError(
      response.status,
      err.code ?? `http_${response.status}`,
      err.message ?? `Something went wrong (error ${response.status}).`,
      err.fields ?? {},
    )
  }
  const name =
    /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1] ??
    'groups.xlsx'
  const href = URL.createObjectURL(await response.blob())
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(href), 10_000)
  return response.headers
}
