import type { ReactNode } from 'react'
import { parseError } from '../lib/errors'
import { Spinner } from './ui'

interface Props {
  isLoading: boolean
  error?: unknown
  isEmpty?: boolean
  empty?: ReactNode
  onRetry?: () => void
  children: ReactNode
}

/** Uniform loading / error / empty handling for every data view. */
export function DataState({ isLoading, error, isEmpty, empty, onRetry, children }: Props) {
  if (isLoading) return <Spinner />
  if (error) {
    const e = parseError(error)
    return (
      <div className="state state-error" role="alert">
        <strong>Could not load data.</strong> {e.message}
        {onRetry && (
          <button className="btn btn-small" onClick={onRetry}>
            Retry
          </button>
        )}
      </div>
    )
  }
  if (isEmpty) return <div className="state state-empty">{empty ?? 'Nothing here yet.'}</div>
  return <>{children}</>
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  const e = parseError(error)
  return (
    <div className="state state-error" role="alert">
      {e.message}
    </div>
  )
}
