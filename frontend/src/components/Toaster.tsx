import { useEffect } from 'react'
import { useAppDispatch, useAppSelector } from '../app/hooks'
import { toastDismissed, type Toast } from '../features/ui/toastSlice'

const KIND_LABEL = { success: 'Done', error: 'Failed', info: 'Note' } as const

function Item({ t }: { t: Toast }) {
  const dispatch = useAppDispatch()
  useEffect(() => {
    const id = setTimeout(() => dispatch(toastDismissed(t.id)), t.kind === 'error' ? 8000 : 4000)
    return () => clearTimeout(id)
  }, [dispatch, t.id, t.kind])
  return (
    <div className={`toast toast-${t.kind}`} role="status">
      <span className="toast-kind">{KIND_LABEL[t.kind]}</span>
      <span className="toast-msg">{t.message}</span>
      <button className="icon-btn" aria-label="Dismiss" onClick={() => dispatch(toastDismissed(t.id))}>
        <svg width="12" height="12" viewBox="0 0 14 14" aria-hidden="true">
          <path d="M3 3l8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
      </button>
    </div>
  )
}

export function Toaster() {
  const toasts = useAppSelector((s) => s.toasts)
  return (
    <div className="toaster" aria-live="polite">
      {toasts.map((t) => (
        <Item key={t.id} t={t} />
      ))}
    </div>
  )
}
