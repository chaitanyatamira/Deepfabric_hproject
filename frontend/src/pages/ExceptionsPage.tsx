import { useSearchParams } from 'react-router-dom'
import { useExceptionsQuery, type ExceptionListArgs } from '../api/api'
import type { ExceptionType, Priority } from '../api/types'
import { DataState } from '../components/DataState'
import { ExceptionsTable } from '../components/ExceptionsTable'
import { Pagination } from '../components/Pagination'
import { EXCEPTION_LABEL, EXCEPTION_TYPES } from '../lib/exceptions'

const LIMIT = 50
type StatusFilter = NonNullable<ExceptionListArgs['status']>

export function ExceptionsPage() {
  const [sp, setSp] = useSearchParams()
  const args: ExceptionListArgs = {
    status: (sp.get('status') as StatusFilter) ?? 'ACTIVE',
    type: sp.getAll('type') as ExceptionType[],
    priority: sp.getAll('priority') as Priority[],
    sort: sp.get('sort') ?? '-risk',
    limit: LIMIT,
    offset: Number(sp.get('offset') ?? 0),
  }
  const set = (k: string, v: string, keepOffset = false) => {
    const next = new URLSearchParams(sp)
    if (v) next.set(k, v)
    else next.delete(k)
    if (!keepOffset) next.delete('offset')
    setSp(next, { replace: true })
  }
  const { data, isLoading, isFetching, error, refetch } = useExceptionsQuery(args)

  return (
    <div className="page">
      <header className="page-head">
        <h1>Exceptions</h1>
        <span className="muted">Problems the planner should look at, highest risk first.</span>
      </header>
      <section className="filters">
        <label className="field inline">
          <span className="field-label">Status</span>
          <select value={args.status} onChange={(e) => set('status', e.target.value)}>
            <option value="ACTIVE">Active (open + acknowledged)</option>
            <option value="OPEN">Open</option>
            <option value="ACKNOWLEDGED">Acknowledged</option>
            <option value="RESOLVED">Resolved</option>
            <option value="ALL">All</option>
          </select>
        </label>
        <label className="field inline">
          <span className="field-label">Type</span>
          <select value={args.type?.[0] ?? ''} onChange={(e) => set('type', e.target.value)}>
            <option value="">Any</option>
            {EXCEPTION_TYPES.map((t) => (
              <option key={t} value={t}>
                {EXCEPTION_LABEL[t]}
              </option>
            ))}
          </select>
        </label>
        <label className="field inline">
          <span className="field-label">Priority</span>
          <select value={args.priority?.[0] ?? ''} onChange={(e) => set('priority', e.target.value)}>
            <option value="">Any</option>
            <option>HIGH</option>
            <option>MED</option>
            <option>LOW</option>
          </select>
        </label>
        <label className="field inline">
          <span className="field-label">Sort</span>
          <select value={args.sort} onChange={(e) => set('sort', e.target.value)}>
            <option value="-risk">Highest risk</option>
            <option value="newest">Newest</option>
            <option value="oldest">Oldest</option>
          </select>
        </label>
      </section>
      <DataState
        isLoading={isLoading}
        error={error}
        onRetry={refetch}
        isEmpty={data?.items.length === 0}
        empty={args.status === 'ACTIVE' ? 'No active exceptions. Every confirmed order has a supported promise.' : 'No exceptions match.'}
      >
        <div className={isFetching ? 'refreshing' : ''}>
          <ExceptionsTable items={data?.items ?? []} />
        </div>
        {data && <Pagination total={data.total} limit={data.limit} offset={data.offset} onChange={(o) => set('offset', String(o), true)} />}
      </DataState>
    </div>
  )
}
