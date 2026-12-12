import { useMemo } from 'react'
import { useExceptionsQuery, useOrdersQuery, useReceiptsQuery } from '../api/api'
import type { OrderStatus, Receipt } from '../api/types'
import { daysBetween, todayIso } from './format'
import { useLookups } from './lookups'

/** Counts in the app shell refresh once a minute; every number comes from an API `total`. */
const POLL = { pollingInterval: 60_000 }
export const OPEN_ORDER: OrderStatus[] = ['CONFIRMED', 'FULFILLING']
/** The API caps list pages at 200; one page covers the whole open inbound book in practice. */
export const RECEIPT_PAGE = 200

export function useOpenReceipts() {
  const q = useReceiptsQuery({ status: ['PLANNED', 'IN_TRANSIT'], limit: RECEIPT_PAGE }, POLL)
  const { arrivalDay, locToday } = useLookups()
  const stats = useMemo(() => {
    const items = q.data?.items ?? []
    // Days are compared at each receipt's location, matching how the planner flags RECEIPT_OVERDUE.
    const overdue = (r: Receipt) => arrivalDay(r) < locToday(r.location_id)
    const daysOut = (r: Receipt) => daysBetween(locToday(r.location_id), arrivalDay(r))
    return {
      complete: !!q.data && q.data.total <= items.length,
      total: q.data?.total,
      units: items.reduce((n, r) => n + r.quantity, 0),
      inTransit: items.filter((r) => r.status === 'IN_TRANSIT').length,
      overdue: items.filter(overdue).length,
      delayed: items.filter((r) => r.is_delayed && !overdue(r)).length,
      thisWeek: items.filter((r) => {
        const d = daysOut(r)
        return d >= 0 && d < 7
      }).length,
      waitingLines: items.reduce((n, r) => n + r.dependent_lines, 0),
    }
  }, [q.data, arrivalDay, locToday])
  return { ...q, stats }
}

export function useLiveCounts() {
  const openEx = useExceptionsQuery({ status: 'OPEN', limit: 1 }, POLL)
  const late = useOrdersQuery({ status: OPEN_ORDER, exception_type: ['LATE_VS_REQUESTED'], limit: 1 }, POLL)
  const unpromisable = useOrdersQuery({ status: OPEN_ORDER, exception_type: ['UNPROMISABLE'], limit: 1 }, POLL)
  const receipts = useOpenReceipts()
  return {
    openExceptions: openEx.data?.total,
    lateOrders: late.data?.total,
    unpromisableOrders: unpromisable.data?.total,
    inbound: receipts.data?.total,
    overdueReceipts: receipts.data ? receipts.stats.overdue : undefined,
  }
}

/** True when a timestamp falls on the viewer's current calendar day. */
export const isToday = (iso: string | null | undefined) => !!iso && todayIso(new Date(iso)) === todayIso()
