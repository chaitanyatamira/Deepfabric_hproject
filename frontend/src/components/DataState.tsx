import type { ReactNode } from 'react'
import { parseError } from '../lib/errors'
import { Skeleton } from './ui'

interface Props {
  isLoading: boolean
  error?: unknown
  isEmpty?: boolean
  empty?: ReactNode
  /** Optional next step shown under the empty message (e.g. a "Clear filters" button). */
  emptyAction?: ReactNode
  onRetry?: () => void
  /** Skeleton height in rows; small panels use fewer. */
  rows?: number
  children: ReactNode
}

/** Uniform loading / error / empty handling for every data view. */
export function DataState({ isLoading, error, isEmpty, empty, emptyAction, onRetry, rows = 6, children }: Props) {
  if (isLoading) return <Skeleton rows={rows} />
  if (error) {
    const e = parseError(error)
    return (
      <div className="alert alert-error" role="alert">
        <span className="alert-icon" aria-hidden="true">!</span>
        <div className="alert-text">
          <strong>Could not load data.</strong> {e.message}
        </div>
        {onRetry && (
          <button className="btn btn-sm" onClick={onRetry}>
            Retry
          </button>
        )}
      </div>
    )
  }
  if (isEmpty)
    return (
      <div className="empty">
        <p>{empty ?? 'Nothing here yet.'}</p>
        {emptyAction}
      </div>
    )
  return <>{children}</>
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  const e = parseError(error)
  return (
    <div className="alert alert-error" role="alert">
      {e.message}
    </div>
  )
}
