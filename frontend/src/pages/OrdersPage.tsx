import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useOrdersQuery, type OrderListArgs } from '../api/api'
import type { ExceptionType, OrderStatus, Priority } from '../api/types'
import { DataState } from '../components/DataState'
import { Pagination } from '../components/Pagination'
import { ExceptionChip, PriorityBadge, RiskMeter, StatusBadge } from '../components/ui'
import { EXCEPTION_LABEL, EXCEPTION_TYPES } from '../lib/exceptions'
import { fmtDate, relDays } from '../lib/format'

const STATUSES: OrderStatus[] = ['DRAFT', 'CONFIRMED', 'FULFILLING', 'SHIPPED', 'CANCELED']
const PRIORITIES: Priority[] = ['HIGH', 'MED', 'LOW']
const SORTS: [string, string][] = [
  ['-risk', 'Highest risk'],
  ['promised_date', 'Promise date'],
  ['requested_date', 'Requested date'],
  ['newest', 'Newest'],
  ['oldest', 'Oldest'],
  ['order_number', 'Order number'],
]
const LIMIT = 25

/** Filters live in the URL so a filtered view can be bookmarked or shared. */
export function useOrderFilters() {
  const [sp, setSp] = useSearchParams()
  const args: OrderListArgs = {
    q: sp.get('q') ?? undefined,
    status: sp.getAll('status') as OrderStatus[],
    priority: sp.getAll('priority') as Priority[],
    exception_type: sp.getAll('exception_type') as ExceptionType[],
    sku_id: sp.get('sku_id') ? Number(sp.get('sku_id')) : undefined,
    location_id: sp.get('location_id') ? Number(sp.get('location_id')) : undefined,
    promised_from: sp.get('promised_from') ?? undefined,
    promised_to: sp.get('promised_to') ?? undefined,
    sort: sp.get('sort') ?? '-risk',
    limit: LIMIT,
    offset: Number(sp.get('offset') ?? 0),
  }
  const update = (patch: Record<string, string | string[] | undefined>, keepOffset = false) => {
    const next = new URLSearchParams(sp)
    for (const [k, v] of Object.entries(patch)) {
      next.delete(k)
      if (Array.isArray(v)) v.forEach((x) => next.append(k, x))
      else if (v) next.set(k, v)
    }
    if (!keepOffset) next.delete('offset')
    setSp(next, { replace: true })
  }
  return { args, update }
}

function MultiToggle<T extends string>({
  label,
  options,
  value,
  onChange,
  render = (v) => v,
}: {
  label: string
  options: T[]
  value: T[]
  onChange: (v: T[]) => void
  render?: (v: T) => string
}) {
  return (
    <fieldset className="toggles">
      <legend>{label}</legend>
      {options.map((o) => {
        const on = value.includes(o)
        return (
          <button
            key={o}
            type="button"
            className={`toggle ${on ? 'on' : ''}`}
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((x) => x !== o) : [...value, o])}
          >
            {render(o)}
          </button>
        )
      })}
    </fieldset>
  )
}

export function OrdersPage() {
  const navigate = useNavigate()
  const { args, update } = useOrderFilters()
  const { data, isLoading, isFetching, error, refetch } = useOrdersQuery(args)
  const [q, setQ] = useState(args.q ?? '')

  // Debounce the search box into the URL.
  useEffect(() => {
    const id = setTimeout(() => {
      if ((args.q ?? '') !== q) update({ q })
    }, 300)
    return () => clearTimeout(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q])

  const anyFilter =
    !!args.q || !!args.sku_id || !!args.location_id ||!!args.status?.length || !!args.priority?.length || !!args.exception_type?.length || !!args.promised_from || !!args.promised_to

  return (
    <div className="page">
      <header className="page-head">
        <h1>Orders</h1>
        <Link className="btn btn-primary" to="/orders/new">
          New order
        </Link>
      </header>

      <section className="filters" aria-label="Filters">
        <input
          className="search"
          type="search"
          placeholder="Search order # or customer"
          aria-label="Search orders"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <MultiToggle label="Status" options={STATUSES} value={args.status ?? []} onChange={(v) => update({ status: v })} />
        <MultiToggle label="Priority" options={PRIORITIES} value={args.priority ?? []} onChange={(v) => update({ priority: v })} />
        <label className="field inline">
          <span className="field-label">Exception</span>
          <select
            value={args.exception_type?.[0] ?? ''}
            onChange={(e) => update({ exception_type: e.target.value ? [e.target.value] : [] })}
          >
            <option value="">Any</option>
            {EXCEPTION_TYPES.map((t) => (
              <option key={t} value={t}>
                {EXCEPTION_LABEL[t]}
              </option>
            ))}
          </select>
        </label>
        <label className="field inline">
          <span className="field-label">Promised from</span>
          <input type="date" value={args.promised_from ?? ''} onChange={(e) => update({ promised_from: e.target.value })} />
        </label>
        <label className="field inline">
          <span className="field-label">to</span>
          <input type="date" value={args.promised_to ?? ''} onChange={(e) => update({ promised_to: e.target.value })} />
        </label>
        <label className="field inline">
          <span className="field-label">Sort</span>
          <select value={args.sort} onChange={(e) => update({ sort: e.target.value })}>
            {SORTS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        {anyFilter && (
          <button
            className="btn btn-small"
            onClick={() => {
              setQ('')
              update({ q: undefined, sku_id: undefined, location_id: undefined, status: [], priority: [], exception_type: [], promised_from: undefined, promised_to: undefined })
            }}
          >
            Clear filters
          </button>
        )}
      </section>

      <DataState
        isLoading={isLoading}
        error={error}
        onRetry={refetch}
        isEmpty={data?.items.length === 0}
        empty={anyFilter ? 'No orders match these filters.' : 'No orders yet. Create one to get a promise date.'}
      >
        <div className={`table-wrap ${isFetching ? 'refreshing' : ''}`}>
          <table className="table" aria-label="Orders">
            <thead>
              <tr>
                <th>Order</th>
                <th>Customer</th>
                <th>Priority</th>
                <th>Status</th>
                <th>Requested</th>
                <th>Promised</th>
                <th>Risk</th>
                <th>Exceptions</th>
              </tr>
            </thead>
            <tbody>
              {data?.items.map((o) => {
                const late = o.requested_ship_date && o.promised_date && o.promised_date > o.requested_ship_date
                return (
                  <tr key={o.id} className="clickable" onClick={() => navigate(`/orders/${o.id}`)}>
                    <td>
                      <Link to={`/orders/${o.id}`} onClick={(e) => e.stopPropagation()}>
                        {o.order_number}
                      </Link>
                    </td>
                    <td>{o.customer_name}</td>
                    <td>
                      <PriorityBadge priority={o.priority} />
                    </td>
                    <td>
                      <StatusBadge status={o.status} />
                    </td>
                    <td>{fmtDate(o.requested_ship_date)}</td>
                    <td className={late ? 'text-bad' : ''}>
                      {o.promised_date ? (
                        <>
                          {fmtDate(o.promised_date)} <span className="muted small">{relDays(o.promised_date)}</span>
                        </>
                      ) : o.status === 'DRAFT' ? (
                        <span className="muted">not planned</span>
                      ) : o.status === 'CONFIRMED' || o.status === 'FULFILLING' ? (
                        <span className="text-bad">no date</span>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>
                      <RiskMeter score={o.risk_score} />
                    </td>
                    <td className="chips">
                      {o.exception_types.map((t) => (
                        <ExceptionChip key={t} type={t} />
                      ))}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {data && (
          <Pagination
            total={data.total}
            limit={data.limit}
            offset={data.offset}
            onChange={(offset) => update({ offset: String(offset) }, true)}
          />
        )}
      </DataState>
    </div>
  )
}
