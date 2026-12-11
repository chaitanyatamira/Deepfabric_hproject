import type { FetchBaseQueryError } from '@reduxjs/toolkit/query'
import type { SerializedError } from '@reduxjs/toolkit'
import type { ApiErrorBody } from '../api/types'

export interface ParsedError {
  status: number | string
  code: string
  message: string
  details?: unknown
  /** True when the user can fix it by reloading (someone else changed the record). */
  stale: boolean
}

const isEnvelope = (d: unknown): d is ApiErrorBody =>
  typeof d === 'object' && d !== null && 'error' in d && typeof (d as ApiErrorBody).error?.code === 'string'

export function parseError(err: unknown): ParsedError {
  if (!err) return { status: 'UNKNOWN', code: 'unknown', message: 'Something went wrong.', stale: false }
  const e = err as FetchBaseQueryError | SerializedError
  if ('status' in e) {
    if (e.status === 'FETCH_ERROR') {
      return { status: e.status, code: 'network', message: 'Cannot reach the server. Is the API running?', stale: false }
    }
    if (e.status === 'PARSING_ERROR') {
      return { status: e.originalStatus, code: 'bad_response', message: `Unexpected response (${e.originalStatus}).`, stale: false }
    }
    if (typeof e.status === 'number' && isEnvelope(e.data)) {
      const { code, message, details } = e.data.error
      return { status: e.status, code, message: friendly(code, message, details), details, stale: code === 'stale_version' }
    }
    return { status: e.status, code: 'http_error', message: `Request failed (${String(e.status)}).`, stale: false }
  }
  return { status: 'UNKNOWN', code: 'client', message: e.message ?? 'Something went wrong.', stale: false }
}

function friendly(code: string, message: string, details: unknown): string {
  switch (code) {
    case 'stale_version':
      return 'Someone else changed this record since you opened it. The latest data has been loaded — review and try again.'
    case 'validation_failed': {
      const errs = details as { loc?: (string | number)[]; msg?: string }[] | undefined
      if (Array.isArray(errs) && errs.length && typeof errs[0] === 'object') {
        return errs.map((x) => `${(x.loc ?? []).filter((p) => p !== 'body').join('.')}: ${x.msg ?? ''}`).join('; ')
      }
      return message
    }
    case 'proposal_stale':
      return `${message} Nothing was applied.`
    case 'ai_unavailable':
      return `AI is unavailable: ${message} Everything else keeps working.`
    case 'ai_failed':
      return `The AI answer could not be used: ${message} It was logged; try again.`
    case 'busy_retry_later':
      return 'The system is busy (lock contention). Please retry in a moment.'
    default:
      return message
  }
}
