import { useState } from 'react'
import { useAuditQuery } from '../api/api'
import { DataState } from '../components/DataState'
import { Pagination } from '../components/Pagination'
import { AuditList } from './OrderDetailPage'

const LIMIT = 50

export function AuditPage() {
  const [entity, setEntity] = useState('')
  const [offset, setOffset] = useState(0)
  const { data, isLoading, isFetching, error, refetch } = useAuditQuery({ entity_type: entity || undefined, limit: LIMIT, offset })
  return (
    <div className="page">
      <header className="page-head">
        <h1>Audit log</h1>
        <span className="muted">Every change, by whom, and why.</span>
      </header>
      <section className="filters">
        <label className="field inline">
          <span className="field-label">Entity</span>
          <select value={entity} onChange={(e) => (setEntity(e.target.value), setOffset(0))}>
            <option value="">All</option>
            {['order', 'order_line', 'receipt', 'inventory_balance', 'shipment', 'exception', 'sku', 'location', 'customer'].map((x) => (
              <option key={x} value={x}>
                {x}
              </option>
            ))}
          </select>
        </label>
      </section>
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.items.length === 0} empty="No audit entries.">
        <div className={isFetching ? 'refreshing' : ''}>
          <AuditList entries={data?.items ?? []} />
        </div>
        {data && <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
      </DataState>
    </div>
  )
}
