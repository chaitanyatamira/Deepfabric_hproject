import { useState } from 'react'
import { useAuditQuery } from '../api/api'
import { DataState } from '../components/DataState'
import { Pagination } from '../components/Pagination'
import { KpiStrip, PageHeader, TablePanel, type Kpi } from '../components/ui'
import { isToday } from '../lib/liveData'
import { AuditList } from './OrderDetailPage'

const LIMIT = 50

export function AuditPage() {
  const [entity, setEntity] = useState('')
  const [offset, setOffset] = useState(0)
  const { data, isLoading, isFetching, error, refetch } = useAuditQuery({ entity_type: entity || undefined, limit: LIMIT, offset })
  const kpis = useAuditKpis()
  return (
    <div className="page">
      <PageHeader title="Audit log" description="Every change to orders, supply and master data: when, by whom (planner or system), and why." />
      <KpiStrip label="Audit summary" items={kpis} />
      <TablePanel
        label="Audit entries"
        title="Changes"
        count={data ? `${data.total} entries` : undefined}
        tools={
        <label className="field">
          <span className="field-label">Record type</span>
          <select value={entity} onChange={(e) => (setEntity(e.target.value), setOffset(0))}>
            <option value="">All</option>
            {['order', 'order_line', 'receipt', 'inventory_balance', 'shipment', 'exception', 'sku', 'location', 'customer'].map((x) => (
              <option key={x} value={x}>
                {x.replace(/_/g, ' ')}
              </option>
            ))}
          </select>
        </label>
        }
      >
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.items.length === 0} empty="No audit entries for this record type.">
        <div className={`panel-body ${isFetching ? 'refreshing' : ''}`}>
          <AuditList entries={data?.items ?? []} />
        </div>
        {data && (
          <div className="panel-foot">
            <Pagination total={data.total} limit={LIMIT} offset={offset} noun="entry" onChange={setOffset} />
          </div>
        )}
      </DataState>
      </TablePanel>
    </div>
  )
}

const RECENT = 200

/** Today's activity from the newest page of entries; shown only when that page reaches back past midnight. */
function useAuditKpis(): Kpi[] {
  const { data } = useAuditQuery({ limit: RECENT })
  const items = data?.items ?? []
  const covered = !!data && (data.total <= items.length || items.some((a) => !isToday(a.occurred_at)))
  const today = covered ? items.filter((a) => isToday(a.occurred_at)) : undefined
  const users = today?.filter((a) => a.actor_type === 'USER').length
  return [
    { label: 'All entries', value: data?.total, sub: 'full history' },
    { label: 'Changes today', value: today?.length, sub: 'since midnight, your time' },
    { label: 'By planners today', value: users, tone: 'good', sub: 'edits, acknowledgements, applies' },
    { label: 'By system today', value: today && users != null ? today.length - users : undefined, tone: 'muted', sub: 're-plans and detected exceptions' },
  ]
}
