import { useEffect } from 'react'
import { useAppDispatch, useAppSelector } from '../app/hooks'
import { toastDismissed, type Toast } from '../features/ui/toastSlice'

function Item({ t }: { t: Toast }) {
  const dispatch = useAppDispatch()
  useEffect(() => {
    const id = setTimeout(() => dispatch(toastDismissed(t.id)), t.kind === 'error' ? 8000 : 4000)
    return () => clearTimeout(id)
  }, [dispatch, t.id, t.kind])
  return (
    <div className={`toast toast-${t.kind}`} role="status">
      <span>{t.message}</span>
      <button className="icon-btn" aria-label="Dismiss" onClick={() => dispatch(toastDismissed(t.id))}>
        ×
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
