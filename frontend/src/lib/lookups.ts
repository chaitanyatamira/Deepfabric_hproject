import { useMemo } from 'react'
import { useLocationsQuery, useSkusQuery } from '../api/api'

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
    }
  }, [locations, skus])
}
