import { useMemo } from 'react'
import { useLocationsQuery, useSkusQuery } from '../api/api'
import type { Receipt } from '../api/types'
import { dayInZone, fmtDate } from './format'

/** id -> code maps for locations and SKUs (both small, cached once). */
export function useLookups() {
  const { data: locations = [] } = useLocationsQuery()
  const { data: skus = [] } = useSkusQuery({ include_inactive: true })
  return useMemo(() => {
    const loc = new Map(locations.map((l) => [l.id, l]))
    const sku = new Map(skus.map((s) => [s.id, s]))
    return {
      locations,
      skus,
      locCode: (id: number | null | undefined) => (id == null ? '—' : loc.get(id)?.code ?? `#${id}`),
      skuCode: (id: number | null | undefined) => (id == null ? '—' : sku.get(id)?.sku_code ?? `#${id}`),
      /** Today at a location: planning dates are that location's calendar days. */
      locToday: (id: number | null | undefined) => dayInZone(new Date(), id == null ? null : loc.get(id)?.timezone),
      /** A receipt's arrival as a date at its location. The planner works in days, so the clock time is not shown. */
      arrivalDay: (r: Pick<Receipt, 'expected_arrival_time' | 'location_id'>) => dayInZone(r.expected_arrival_time, loc.get(r.location_id)?.timezone),
      arrivalText: (iso: string, locationId: number) => fmtDate(dayInZone(iso, loc.get(locationId)?.timezone)),
    }
  }, [locations, skus])
}
