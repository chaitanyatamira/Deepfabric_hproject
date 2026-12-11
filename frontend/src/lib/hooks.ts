import { useCallback, useMemo } from 'react'
import { useAppDispatch } from '../app/hooks'
import { toastAdded, type ToastKind } from '../features/ui/toastSlice'

export function useToast() {
  const dispatch = useAppDispatch()
  return useCallback((kind: ToastKind, message: string) => dispatch(toastAdded(kind, message)), [dispatch])
}

/** A key per distinct request body. Re-submitting the same body (double click, retry after a network drop) reuses
 *  the key so the API deduplicates it; editing the form produces a new key, because the API remembers the outcome
 *  (including a 4xx) of each key and would reject the same key with a different body. */
export function useIdempotencyKey(body: unknown): string {
  const sig = JSON.stringify(body ?? null)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => globalThis.crypto?.randomUUID?.() ?? `k-${Date.now()}-${Math.random().toString(36).slice(2)}`, [sig])
}
