import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useOrdersQuery, type OrderListArgs } from '../api/api'
import type { ExceptionType, OrderStatus, OrderSummary, Priority } from '../api/types'
import { DataState } from '../components/DataState'
import { Pagination } from '../components/Pagination'
import { downloadCsv, ExceptionChip, KpiStrip, PageHeader, PriorityBadge, RiskMeter, SearchIcon, SortTh, StatusBadge, TablePanel, type Kpi } from '../components/ui'
import { IconDownload, IconPlus } from '../components/icons'
import { OPEN_ORDER } from '../lib/liveData'
import { EXCEPTION_LABEL, EXCEPTION_TYPES, mostSevere } from '../lib/exceptions'
import { daysBetween, daysLate, fmtDate, relDays, todayIso } from '../lib/format'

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
  variant,
}: {
  label: string
  options: T[]
  value: T[]
  onChange: (v: T[]) => void
  render?: (v: T) => string
  /** 'dot': a coloured dot per option (statuses); 'text': coloured label (priorities). Colour classes are keyed by option. */
  variant: 'dot' | 'text'
}) {
  return (
    <fieldset className="toggles">
      <legend>{label}</legend>
      <span className="pill-group">
        {options.map((o) => {
          const on = value.includes(o)
          return (
            <button
              key={o}
              type="button"
              className={`pill-toggle pill-v-${variant} opt-${o.toLowerCase()} ${on ? 'on' : ''}`}
              aria-pressed={on}
              onClick={() => onChange(on ? value.filter((x) => x !== o) : [...value, o])}
            >
              {variant === 'dot' && <span className="pill-dot" aria-hidden="true" />}
              {render(o)}
            </button>
          )
        })}
      </span>
    </fieldset>
  )
}

const STATUS_TEXT: Record<OrderStatus, string> = { DRAFT: 'Draft', CONFIRMED: 'Confirmed', FULFILLING: 'Fulfilling', SHIPPED: 'Shipped', CANCELED: 'Canceled' }

/** Promise date + how it compares with the requested date. */
/**
 * Promised date plus one honest qualifier. Promise dates are calendar days at the shipping location and are
 * rolled forward by the periodic background replan, so between a location's midnight and the next replan an
 * unshipped order can still show yesterday's date. That is "past due", never a neutral "1d ago".
 */
export function PromiseCell({ o }: { o: OrderSummary }) {
  if (!o.promised_date) {
    if (o.status === 'DRAFT') return <span className="muted">Not planned</span>
    if (o.status === 'CONFIRMED' || o.status === 'FULFILLING') return <span className="text-bad strong">No date</span>
    return <span className="muted">—</span>
  }
  return (
    <>
      <span>{fmtDate(o.promised_date)}</span>
      <PromiseQualifier status={o.status} requested={o.requested_ship_date} promised={o.promised_date} />
    </>
  )
}

export function PromiseQualifier({ status, requested, promised }: { status: OrderStatus; requested: string | null; promised: string }) {
  const late = daysLate(requested, promised)
  if (late != null && late > 0) return <span className="late"> · {late}d late</span>
  const open = status === 'CONFIRMED' || status === 'FULFILLING'
  const overdue = daysBetween(promised, todayIso())
  if (open && overdue > 0)
    return (
      <span
        className="past-due"
        title="The promised day has passed and the order has not shipped. The next background replan moves the promise to the location's current day."
      >
        {' '}
        · past due
      </span>
    )
  if (open && overdue === 0) return <span className="muted small"> · due today</span>
  return <span className="muted small"> · {relDays(promised)}</span>
}

export function ExceptionSummary({ types }: { types: ExceptionType[] }) {
  const top = mostSevere(types)
  if (!top) return <span className="muted">—</span>
  const rest = types.filter((t) => t !== top)
  return (
    <span className="nowrap" title={types.map((t) => EXCEPTION_LABEL[t]).join(', ')}>
      <ExceptionChip type={top} />
      {rest.length > 0 && <span className="exc-more">+{rest.length}</span>}
    </span>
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

  // Keep the box in sync when the URL changes from outside (e.g. the top-bar search).
  useEffect(() => {
    setQ(args.q ?? '')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [args.q])

  const kpis = useOrderKpis()

  const anyFilter =
    !!args.q || !!args.sku_id || !!args.location_id || !!args.status?.length || !!args.priority?.length || !!args.exception_type?.length || !!args.promised_from || !!args.promised_to
  const clear = () => {
    setQ('')
    update({ q: undefined, sku_id: undefined, location_id: undefined, status: [], priority: [], exception_type: [], promised_from: undefined, promised_to: undefined })
  }
  const sortBy = (key: string) => update({ sort: key })
  const exportCsv = () =>
    data &&
    downloadCsv(
      'orders.csv',
      ['Order', 'Customer', 'Priority', 'Status', 'Requested', 'Promised', 'Risk', 'Exceptions'],
      data.items.map((o) => [o.order_number, o.customer_name, o.priority, o.status, o.requested_ship_date, o.promised_date, o.risk_score, o.exception_types.map((t) => EXCEPTION_LABEL[t]).join('; ')]),
    )

  return (
    <div className="page">
      <PageHeader
        title="Orders"
        description="Every customer order with its promised ship date. Highest risk first, so late and unpromisable orders surface at the top."
        actions={
          <>
            <button className="btn" onClick={exportCsv} disabled={!data?.items.length} title="Download the rows on this page as CSV">
              <IconDownload /> Export CSV
            </button>
            <Link className="btn btn-primary" to="/orders/new">
              <IconPlus /> New order
            </Link>
          </>
        }
      />

      <KpiStrip label="Order summary" items={kpis} />

      <section className="toolbar" aria-label="Filters">
        <div className="toolbar-row">
          <label className="search">
            <SearchIcon />
            <input type="search" placeholder="Search order # or customer" aria-label="Search orders" value={q} onChange={(e) => setQ(e.target.value)} />
          </label>
          <MultiToggle label="Status" options={STATUSES} value={args.status ?? []} onChange={(v) => update({ status: v })} render={(s) => STATUS_TEXT[s]} variant="dot" />
          <MultiToggle label="Priority" options={PRIORITIES} value={args.priority ?? []} onChange={(v) => update({ priority: v })} variant="text" />
        </div>
        <div className="toolbar-row">
          <label className="field">
            <span className="field-label">Exception</span>
            <select value={args.exception_type?.[0] ?? ''} onChange={(e) => update({ exception_type: e.target.value ? [e.target.value] : [] })}>
              <option value="">Any</option>
              {EXCEPTION_TYPES.map((t) => (
                <option key={t} value={t}>
                  {EXCEPTION_LABEL[t]}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">Promised from</span>
            <input type="date" value={args.promised_from ?? ''} onChange={(e) => update({ promised_from: e.target.value })} />
          </label>
          <label className="field">
            <span className="field-label">to</span>
            <input type="date" value={args.promised_to ?? ''} onChange={(e) => update({ promised_to: e.target.value })} />
          </label>
          <label className="field">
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
            <button className="btn btn-ghost btn-sm" onClick={clear}>
              Clear filters
            </button>
          )}
        </div>
      </section>

      <TablePanel title={anyFilter ? 'Filtered orders' : 'All orders'} count={data ? `${data.total} ${data.total === 1 ? 'order' : 'orders'}` : undefined}>
        <DataState
          isLoading={isLoading}
          error={error}
          onRetry={refetch}
          isEmpty={data?.items.length === 0}
          empty={anyFilter ? 'No orders match these filters.' : 'No orders yet. Create one to get a promise date.'}
          emptyAction={
            anyFilter ? (
              <button className="btn btn-sm" onClick={clear}>
                Clear filters
              </button>
            ) : (
              <Link className="btn btn-sm btn-primary" to="/orders/new">
                New order
              </Link>
            )
          }
        >
          <div className={`table-wrap ${isFetching ? 'refreshing' : ''}`}>
            <table className="table" aria-label="Orders">
              <thead>
                <tr>
                  <SortTh label="Order" active={args.sort === 'order_number'} dir="asc" onClick={() => sortBy('order_number')} />
                  <th className="col-priority">Priority</th>
                  <th>Status</th>
                  <SortTh className="col-requested" label="Requested" active={args.sort === 'requested_date'} dir="asc" onClick={() => sortBy('requested_date')} />
                  <SortTh label="Promised" active={args.sort === 'promised_date'} dir="asc" onClick={() => sortBy('promised_date')} />
                  <SortTh label="Risk" active={args.sort === '-risk'} dir="desc" onClick={() => sortBy('-risk')} />
                  <th>Exceptions</th>
                </tr>
              </thead>
              <tbody>
                {data?.items.map((o) => {
                  const late = o.requested_ship_date && o.promised_date && o.promised_date > o.requested_ship_date
                  return (
                    <tr key={o.id} className={`clickable ${o.status === 'CANCELED' || o.status === 'SHIPPED' ? 'dim' : ''}`} onClick={() => navigate(`/orders/${o.id}`)}>
                      <td>
                        <Link className="order-link" to={`/orders/${o.id}`} onClick={(e) => e.stopPropagation()}>
                          {o.order_number}
                        </Link>
                        <span className="sub">{o.customer_name}</span>
                      </td>
                      <td className="col-priority">
                        <PriorityBadge priority={o.priority} />
                      </td>
                      <td>
                        <StatusBadge status={o.status} />
                      </td>
                      <td className="nowrap col-requested">{fmtDate(o.requested_ship_date)}</td>
                      <td className={`nowrap ${late ? 'text-bad' : ''}`}>
                        <PromiseCell o={o} />
                      </td>
                      <td>
                        <RiskMeter score={o.risk_score} />
                      </td>
                      <td>
                        <ExceptionSummary types={o.exception_types} />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {data && (
            <div className="panel-foot">
              <Pagination total={data.total} limit={data.limit} offset={data.offset} noun="order" onChange={(offset) => update({ offset: String(offset) }, true)} />
            </div>
          )}
        </DataState>
      </TablePanel>
    </div>
  )
}

/** Header numbers: each is the `total` of a real list query (limit=1), and each cell links to that filter. */
function useOrderKpis(): Kpi[] {
  const base = { limit: 1, sort: '-risk' }
  const open = useOrdersQuery({ ...base, status: OPEN_ORDER }).data?.total
  const openHigh = useOrdersQuery({ ...base, status: OPEN_ORDER, priority: ['HIGH'] }).data?.total
  const late = useOrdersQuery({ ...base, status: OPEN_ORDER, exception_type: ['LATE_VS_REQUESTED'] }).data?.total
  const unpromisable = useOrdersQuery({ ...base, status: OPEN_ORDER, exception_type: ['UNPROMISABLE'] }).data?.total
  const fulfilling = useOrdersQuery({ ...base, status: ['FULFILLING'] }).data?.total
  const drafts = useOrdersQuery({ ...base, status: ['DRAFT'] }).data?.total
  const shipped = useOrdersQuery({ ...base, status: ['SHIPPED'] }).data?.total
  const openQs = 'status=CONFIRMED&status=FULFILLING'
  return [
    { label: 'Open orders', value: open, sub: openHigh != null ? `${openHigh} high priority` : undefined, to: `/orders?${openQs}` },
    { label: 'Late', value: late, tone: 'bad', sub: open != null ? `of ${open} open orders` : undefined, to: `/orders?${openQs}&exception_type=LATE_VS_REQUESTED` },
    { label: 'Unpromisable', value: unpromisable, tone: 'warn', sub: 'no supply, no lead time', to: `/orders?${openQs}&exception_type=UNPROMISABLE` },
    { label: 'Drafts', value: drafts, tone: 'muted', sub: 'hold no stock yet', to: '/orders?status=DRAFT' },
    { label: 'Shipped', value: shipped, tone: 'good', sub: fulfilling != null ? `${fulfilling} partly shipped` : undefined, to: '/orders?status=SHIPPED' },
  ]
}
