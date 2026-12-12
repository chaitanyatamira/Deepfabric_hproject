import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  useAddLineMutation,
  useAuditQuery,
  useCancelOrderMutation,
  useClearOverrideMutation,
  useConfirmOrderMutation,
  useDeleteDraftOrderMutation,
  useDeleteLineMutation,
  useOrderQuery,
  useReassignLineMutation,
  useReleaseLineMutation,
  useSetOverrideMutation,
  useShipShipmentMutation,
  useTimelineQuery,
  useUpdateLineMutation,
  useUpdateOrderMutation,
} from '../api/api'
import type { OrderDetail, OrderLine, Priority } from '../api/types'
import { ActionDialog, Field } from '../components/ActionDialog'
import { AiSummaryPanel } from '../components/AiSummaryPanel'
import { AllocationBar } from '../components/AllocationBar'
import { DataState } from '../components/DataState'
import { AttentionList } from '../components/ExceptionsTable'
import { Badge, BasisBadge, Breadcrumbs, KpiStrip, Menu, PriorityBadge, RiskMeter, StatusBadge, TablePanel, type Kpi } from '../components/ui'
import { IconCheck, IconEdit, IconPlus } from '../components/icons'
import { parseError } from '../lib/errors'
import { daysLate, fmtDate, fmtDateTime, humanizeDates, plural } from '../lib/format'
import { useIdempotencyKey, useToast } from '../lib/hooks'
import { useLookups } from '../lib/lookups'
import { PromiseQualifier } from './OrdersPage'

type Dialog =
  | { kind: 'confirm' | 'cancel' | 'edit' | 'addLine' | 'deleteDraft' }
  | { kind: 'editLine' | 'release' | 'override' | 'reassign' | 'deleteLine'; line: OrderLine }

type Tab = 'shipments' | 'timeline' | 'audit'

export function OrderDetailPage() {
  const id = Number(useParams().id)
  const { data: order, isLoading, error, refetch } = useOrderQuery(id)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [tab, setTab] = useState<Tab>('shipments')

  return (
    <div className="page">
      <Breadcrumbs items={[{ label: 'Orders', to: '/orders' }, { label: order?.order_number ?? '…' }]} />
      <DataState isLoading={isLoading} error={error} onRetry={refetch} rows={4}>
        {order && (
          <>
            <OrderHeader order={order} onAction={setDialog} />
            <OrderFigures order={order} />
            <div className="with-aside">
              <div className="stack">
                <LinesSection order={order} onAction={setDialog} />
                <section className="table-panel" aria-label="Order records">
                  <nav className="tabs panel-tabs" role="tablist" aria-label="Order records">
                    {(['shipments', 'timeline', 'audit'] as Tab[]).map((t) => (
                      <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)}>
                        {t === 'shipments' ? 'Shipments' : t === 'timeline' ? 'Supply timeline' : 'History'}
                        {t === 'shipments' && order.shipments.length > 0 && <span className="count">{order.shipments.length}</span>}
                      </button>
                    ))}
                  </nav>
                  <div className="panel-body">
                    {tab === 'shipments' && <ShipmentsSection order={order} />}
                    {tab === 'timeline' && <TimelineSection orderId={order.id} />}
                    {tab === 'audit' && <AuditSection orderId={order.id} />}
                  </div>
                </section>
              </div>
              <aside className="aside" aria-label="Order summary and attention">
                <OrderSummary order={order} />
                <Attention order={order} />
                {order.status !== 'DRAFT' && <AiSummaryPanel order={order} onOpen={(kind, line) => setDialog({ kind, line })} />}
              </aside>
            </div>
            {dialog && <OrderDialog order={order} dialog={dialog} onClose={() => setDialog(null)} />}
          </>
        )}
      </DataState>
    </div>
  )
}

const isOpen = (o: OrderDetail) => o.status === 'CONFIRMED' || o.status === 'FULFILLING'
const isEditable = (o: OrderDetail) => o.status === 'DRAFT' || isOpen(o)

/** "12d late" / "on time" against the order's requested date. */
function Lateness({ requested, promised }: { requested: string | null; promised: string | null }) {
  const d = daysLate(requested, promised)
  if (d == null) return null
  if (d > 0) return <span className="late">{d}d late</span>
  return <span className="early">{d === 0 ? 'on requested date' : `${-d}d early`}</span>
}

function OrderHeader({ order: o, onAction }: { order: OrderDetail; onAction: (d: Dialog) => void }) {
  return (
    <header className="page-header">
      <div className="page-header-row">
        <div className="page-header-text">
          <div className="order-title">
            <h1 className="order-number">{o.order_number}</h1>
            <StatusBadge status={o.status} />
            <PriorityBadge priority={o.priority} />
          </div>
          <p className="order-sub">{o.customer_name}</p>
        </div>
        <div className="page-actions">
          {o.status === 'DRAFT' && (
            <button className="btn btn-primary" disabled={!o.lines.some((l) => !l.deleted)} onClick={() => onAction({ kind: 'confirm' })}>
              <IconCheck /> Confirm order
            </button>
          )}
          {isEditable(o) && (
            <>
              <button className="btn" onClick={() => onAction({ kind: 'edit' })}>
                <IconEdit /> Edit order
              </button>
              <button className="btn" onClick={() => onAction({ kind: 'addLine' })}>
                <IconPlus /> Add line
              </button>
            </>
          )}
          {o.status === 'DRAFT' && (
            <button className="btn btn-ghost btn-danger-quiet" onClick={() => onAction({ kind: 'deleteDraft' })}>
              Delete draft
            </button>
          )}
          {isOpen(o) && (
            <button className="btn btn-ghost btn-danger-quiet" onClick={() => onAction({ kind: 'cancel' })}>
              Cancel order
            </button>
          )}
        </div>
      </div>
      {o.cancel_reason && <p className="cancel-note">Canceled: {o.cancel_reason}</p>}
    </header>
  )
}

/** Units by where they stand, summed over the live lines (same numbers as the allocation bars). */
function OrderFigures({ order: o }: { order: OrderDetail }) {
  const lines = o.lines.filter((l) => !l.deleted)
  const sum = (f: (l: OrderLine) => number) => lines.reduce((n, l) => n + f(l), 0)
  const ordered = sum((l) => l.qty - l.canceled_qty)
  const shipped = sum((l) => l.shipped_qty)
  const planned = isOpen(o)
  const late = daysLate(o.requested_ship_date, o.promised_date)
  const items: Kpi[] = [
    { label: 'Ordered', value: ordered.toLocaleString(), sub: plural(lines.length, 'line') },
    { label: 'Shipped', value: shipped.toLocaleString(), tone: 'good', sub: shipped ? `of ${ordered.toLocaleString()} units` : 'nothing yet' },
  ]
  if (planned)
    items.push(
      { label: 'From stock', value: sum((l) => l.allocated_qty + l.released_qty).toLocaleString(), tone: 'good', sub: 'on hand or released' },
      { label: 'From inbound', value: sum((l) => l.pegged_qty).toLocaleString(), sub: 'waiting on receipts' },
      { label: 'Short', value: sum((l) => l.short_qty) || 0, tone: 'bad', sub: 'no supply planned' },
    )
  if (o.status !== 'DRAFT')
    items.push({
      label: 'Promised',
      value: o.promised_date ? fmtDate(o.promised_date) : planned ? 'No date' : '—',
      tone: (late != null && late > 0) || (planned && !o.promised_date) ? 'bad' : 'total',
      sub:
        late == null
          ? o.requested_ship_date
            ? `requested ${fmtDate(o.requested_ship_date)}`
            : 'no requested date'
          : late > 0
            ? `${late}d after requested ${fmtDate(o.requested_ship_date)}`
            : late === 0
              ? 'on the requested date'
              : `${-late}d before requested ${fmtDate(o.requested_ship_date)}`,
    })
  return <KpiStrip compact label="Order figures" items={items} />
}

function OrderSummary({ order: o }: { order: OrderDetail }) {
  const { locCode } = useLookups()
  const late = o.requested_ship_date && o.promised_date && o.promised_date > o.requested_ship_date
  const lines = o.lines.filter((l) => !l.deleted)
  const shipped = o.shipments.filter((s) => s.status === 'SHIPPED').reduce((n, s) => n + s.qty, 0)
  const ordered = lines.reduce((n, l) => n + l.qty, 0)
  return (
    <section className="aside-panel" aria-labelledby="summary-h">
      <h2 id="summary-h">Order summary</h2>
      <div className="aside-body">
        <dl className="kv">
          <dt>Customer</dt>
          <dd>{o.customer_name}</dd>
          <dt>Requested ship</dt>
          <dd>{fmtDate(o.requested_ship_date)}</dd>
          <dt>Promised (all lines)</dt>
          <dd className={late ? 'text-bad' : ''}>
            {o.promised_date ? (
              <>
                {fmtDate(o.promised_date)}
                <PromiseQualifier status={o.status} requested={o.requested_ship_date} promised={o.promised_date} />
              </>
            ) : isOpen(o) ? (
              <span className="text-bad">No date</span>
            ) : (
              '—'
            )}
          </dd>
          <dt>Risk</dt>
          <dd>
            <RiskMeter score={o.risk_score} />
          </dd>
          <dt>Preferred location</dt>
          <dd>{o.preferred_location_id ? locCode(o.preferred_location_id) : 'Any'}</dd>
          <dt>Lines</dt>
          <dd>
            {lines.length} <span className="muted">· {ordered.toLocaleString()} units</span>
          </dd>
          <dt>Shipped</dt>
          <dd>{shipped ? `${shipped.toLocaleString()} of ${ordered.toLocaleString()} units` : <span className="muted">None yet</span>}</dd>
          <dt>Confirmed</dt>
          <dd>{fmtDateTime(o.confirmed_at)}</dd>
        </dl>
      </div>
    </section>
  )
}

function Attention({ order: o }: { order: OrderDetail }) {
  const items = o.exceptions.filter((e) => e.status !== 'RESOLVED').sort((a, b) => b.severity - a.severity)
  if (!items.length) return null
  const open = items.filter((e) => e.status === 'OPEN').length
  const worst = items[0].severity
  return (
    <section className={`attention ${worst >= 4 ? '' : 'attention-warn'}`} aria-labelledby="attention-h">
      <div className="attention-head">
        <h2 id="attention-h">
          Needs attention
          <span className="section-count">
            {open} open{items.length > open ? ` · ${items.length - open} acknowledged` : ''}
          </span>
        </h2>
      </div>
      <AttentionList items={items} />
    </section>
  )
}

function LinesSection({ order: o, onAction }: { order: OrderDetail; onAction: (d: Dialog) => void }) {
  const { locCode } = useLookups()
  const [expanded, setExpanded] = useState<number | null>(null)
  const [clearOverride] = useClearOverrideMutation()
  const toast = useToast()
  const lines = o.lines.filter((l) => !l.deleted)
  const removed = o.lines.filter((l) => l.deleted)

  const doClear = async (l: OrderLine) => {
    try {
      await clearOverride({ id: o.id, lineId: l.id, expected_version: o.version }).unwrap()
      toast('success', `Override removed from line ${l.line_no}.`)
    } catch (e) {
      toast('error', parseError(e).message)
    }
  }

  return (
    <TablePanel
      label="Order lines"
      title="Lines"
      count={plural(lines.length, 'line')}
      tools={removed.length > 0 ? <span className="section-note">{plural(removed.length, 'removed line')} hidden</span> : undefined}
    >
      <DataState isLoading={false} isEmpty={lines.length === 0} empty="This order has no lines. Add one to plan it.">
        <div className="table-wrap">
          <table className="table lines-table" aria-label="Lines">
            <thead>
              <tr>
                <th className="num">#</th>
                <th>SKU</th>
                <th className="num">Ordered</th>
                <th title="Covered by stock on hand / by inbound receipts / not covered">Supply</th>
                <th>Ships from</th>
                <th>Promise</th>
                <th>
                  <span className="sr-only">Row actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <LineRow
                  key={l.id}
                  order={o}
                  line={l}
                  expanded={expanded === l.id}
                  onToggle={() => setExpanded(expanded === l.id ? null : l.id)}
                  onAction={onAction}
                  onClearOverride={() => doClear(l)}
                  locCode={locCode}
                />
              ))}
            </tbody>
          </table>
        </div>
      </DataState>
    </TablePanel>
  )
}

function ShipmentsSection({ order: o }: { order: OrderDetail }) {
  const { locCode } = useLookups()
  const [ship] = useShipShipmentMutation()
  const toast = useToast()
  const doShip = async (shipmentId: number) => {
    try {
      await ship(shipmentId).unwrap()
      toast('success', 'Shipment marked shipped.')
    } catch (e) {
      toast('error', parseError(e).message)
    }
  }
  return (
    <DataState isLoading={false} isEmpty={o.shipments.length === 0} empty="Nothing released yet. Release on-hand stock from a line's Actions menu.">
      <div className="table-wrap">
        <table className="table table-compact" aria-label="Shipments">
          <thead>
            <tr>
              <th>Shipment</th>
              <th className="num">Line</th>
              <th>Location</th>
              <th className="num">Qty</th>
              <th>Status</th>
              <th>Released</th>
              <th>Shipped</th>
              <th>
                <span className="sr-only">Row actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {o.shipments.map((s) => (
              <tr key={s.id} className={s.status === 'CANCELED' ? 'dim' : ''}>
                <td className="mono">#{s.id}</td>
                <td className="num">{o.lines.find((l) => l.id === s.order_line_id)?.line_no ?? s.order_line_id}</td>
                <td>{locCode(s.location_id)}</td>
                <td className="num">{s.qty}</td>
                <td>
                  <Badge tone={s.status === 'SHIPPED' ? 'good' : s.status === 'CANCELED' ? 'muted' : 'info'}>
                    {s.status === 'RELEASED' ? 'Released' : s.status === 'SHIPPED' ? 'Shipped' : 'Canceled'}
                  </Badge>
                </td>
                <td className="nowrap">{fmtDateTime(s.released_at)}</td>
                <td className="nowrap">{fmtDateTime(s.shipped_at)}</td>
                <td>
                  <div className="row-actions">
                    {s.status === 'RELEASED' && (
                      <button className="btn btn-sm" onClick={() => doShip(s.id)}>
                        Mark shipped
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </DataState>
  )
}

function LineRow({
  order: o,
  line: l,
  expanded,
  onToggle,
  onAction,
  onClearOverride,
  locCode,
}: {
  order: OrderDetail
  line: OrderLine
  expanded: boolean
  onToggle: () => void
  onAction: (d: Dialog) => void
  onClearOverride: () => void
  locCode: (id: number | null) => string
}) {
  const open = isOpen(o)
  const editable = isEditable(o) && l.open_qty > 0
  const planned = open && l.open_qty > 0
  const effective = l.override_date ?? l.promised_date
  const panelId = `why-${l.id}`
  return (
    <>
      <tr className={`line-row ${expanded ? 'open' : ''}`}>
        <td className="num muted">{l.line_no}</td>
        <td>
          <div className="line-sku">
            <Link to={`/skus/${l.sku_id}`}>{l.sku_code ?? `#${l.sku_id}`}</Link>
          </div>
        </td>
        <td className="num">
          <span className="line-qty">{l.qty}</span>
          {l.open_qty !== l.qty && <span className="sub">{l.open_qty} open</span>}
        </td>
        <td>
          <AllocationBar line={l} planned={planned} />
        </td>
        <td className="nowrap">
          {planned ? <span className="strong">{locCode(l.planned_location_id)}</span> : <span className="muted">—</span>}
          {l.preferred_location_id && <span className="sub">pref. {locCode(l.preferred_location_id)}</span>}
        </td>
        <td>
          {planned || l.override_date ? (
            <div className="promise">
              {effective ? (
                <span className="promise-date" title={l.override_date ? `Manual override: ${l.override_reason ?? ''}. Computed: ${fmtDate(l.promised_date)}` : undefined}>
                  {fmtDate(effective)}
                </span>
              ) : (
                <span className="promise-date text-bad">No date</span>
              )}
              <span className="promise-meta">
                {planned && <BasisBadge basis={l.promise_basis} />}
                {l.override_date && <Badge tone="neutral">override</Badge>}
                <Lateness requested={o.requested_ship_date} promised={effective} />
              </span>
              {l.override_date && <span className="sub">computed {fmtDate(l.promised_date)}</span>}
            </div>
          ) : (
            <span className="muted">—</span>
          )}
        </td>
        <td>
          <div className="row-actions">
            {planned && (
              <button className="btn btn-sm btn-ghost" aria-expanded={expanded} aria-controls={panelId} onClick={onToggle}>
                <span className="chev" aria-hidden="true">
                  ›
                </span>
                {expanded ? 'Hide' : 'Why?'}
              </button>
            )}
            {editable && (
              <Menu label="Actions">
                  {open && l.allocated_qty > 0 && <button onClick={() => onAction({ kind: 'release', line: l })}>Release to ship…</button>}
                  {open && <button onClick={() => onAction({ kind: 'reassign', line: l })}>Reassign location…</button>}
                  {open && <button onClick={() => onAction({ kind: 'override', line: l })}>Override promise…</button>}
                  {open && l.override_date && <button onClick={onClearOverride}>Clear override</button>}
                  <button onClick={() => onAction({ kind: 'editLine', line: l })}>Change quantity / location…</button>
                  <hr />
                  <button className="danger" onClick={() => onAction({ kind: 'deleteLine', line: l })}>
                    Remove line…
                  </button>
                </Menu>
            )}
          </div>
        </td>
      </tr>
      {expanded && (
        <tr className="why-row">
          <td colSpan={7} id={panelId}>
            <div className="detail-panel">
              <div>
                <h4>Why this date</h4>
                <p>{l.promise_reason ? humanizeDates(l.promise_reason) : 'No explanation recorded.'}</p>
                {l.override_reason && (
                  <>
                    <h4 className="mt">Override reason</h4>
                    <p>{l.override_reason}</p>
                  </>
                )}
              </div>
              <div>
                <h4>Supply assigned to this line</h4>
                {l.pegs.length > 0 ? (
                  <div className="table-wrap">
                    <table className="table table-compact table-plain" aria-label={`Supply for line ${l.line_no}`}>
                      <thead>
                        <tr>
                          <th>Source</th>
                          <th>Location</th>
                          <th className="num">Qty</th>
                          <th>Available</th>
                        </tr>
                      </thead>
                      <tbody>
                        {l.pegs.map((p, i) => (
                          <tr key={i}>
                            <td>{p.source_type === 'ON_HAND' ? 'Stock on hand' : `Receipt ${p.receipt_number ?? p.receipt_id}`}</td>
                            <td>{locCode(p.location_id)}</td>
                            <td className="num">{p.qty}</td>
                            <td className="nowrap">{fmtDate(p.available_date)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="muted">No supply is assigned to this line.</p>
                )}
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  )
}

function TimelineSection({ orderId }: { orderId: number }) {
  const { data, isLoading, error, refetch } = useTimelineQuery(orderId)
  return (
    <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.length === 0} empty="No planned lines to show." rows={4}>
      <div className="section-stack">
        {data?.map((sec) => (
          <section className="section" key={sec.line_id}>
            <h3>
              <span className="mono">{sec.sku_code}</span> at {sec.location_code ?? '—'} <span className="muted small">line #{sec.line_id}</span>
            </h3>
            <div className="timeline-grid">
              <div className="table-wrap">
                <table className="table table-compact table-plain" aria-label="Supply and demand events">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Event</th>
                      <th className="num">Qty</th>
                      <th>Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sec.events.map((e, i) => (
                      <tr key={i} className={e.this_order ? 'highlight' : ''}>
                        <td className="nowrap">{e.at ? fmtDateTime(e.at) : fmtDate(e.date)}</td>
                        <td className="nowrap">
                          <Badge tone={e.kind === 'DEMAND' ? 'neutral' : e.kind === 'RECEIPT' ? 'info' : e.kind === 'ON_HAND' ? 'good' : 'muted'}>
                            {e.kind === 'ON_HAND' ? 'On hand' : e.kind.charAt(0) + e.kind.slice(1).toLowerCase()}
                          </Badge>
                          {e.this_order && <span className="sub">this order</span>}
                        </td>
                        <td className="num">{e.qty ?? ''}</td>
                        <td>
                          {e.ref && <strong>{e.ref} </strong>}
                          {e.detail}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <AtpTable points={sec.atp} />
            </div>
          </section>
        ))}
      </div>
    </DataState>
  )
}

export function AtpTable({ points, caption }: { points: { date: string; cumulative_supply: number; cumulative_allocated: number; atp: number }[]; caption?: string }) {
  if (!points.length) return <p className="muted small">No ATP data.</p>
  return (
    <div className="table-wrap">
      <table className="table table-compact table-plain" aria-label={caption ?? 'Available to promise'}>
        <thead>
          <tr>
            <th>From</th>
            <th className="num">Supply (cum.)</th>
            <th className="num">Committed (cum.)</th>
            <th className="num">ATP</th>
          </tr>
        </thead>
        <tbody>
          {points.map((p) => (
            <tr key={p.date}>
              <td className="nowrap">{fmtDate(p.date)}</td>
              <td className="num">{p.cumulative_supply}</td>
              <td className="num">{p.cumulative_allocated}</td>
              <td className={`num strong ${p.atp === 0 ? 'text-bad' : ''}`}>{p.atp}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function AuditSection({ orderId }: { orderId: number }) {
  const { data, isLoading, error, refetch } = useAuditQuery({ order_id: orderId, limit: 100 })
  return (
    <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.items.length === 0} empty="No history yet." rows={4}>
      <AuditList entries={data?.items ?? []} />
    </DataState>
  )
}

const humanize = (action: string) => action.replace(/[._]/g, ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase())

export function AuditList({ entries }: { entries: import('../api/types').AuditEntry[] }) {
  return (
    <div className="table-wrap">
      <table className="table table-compact" aria-label="Audit log">
        <thead>
          <tr>
            <th>When</th>
            <th>Who</th>
            <th>Action</th>
            <th>Record</th>
            <th>Reason</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((a) => (
            <tr key={a.id}>
              <td className="nowrap">{fmtDateTime(a.occurred_at)}</td>
              <td className="nowrap">{a.actor_type === 'SYSTEM' ? <span className="muted">System</span> : `User ${a.actor_id ?? ''}`}</td>
              <td>
                <span className="tag" title={a.action}>
                  {humanize(a.action)}
                </span>
              </td>
              <td className="nowrap">
                <span className="muted">{a.entity_type.replace(/_/g, ' ')}</span> #{a.entity_id}
              </td>
              <td>
                {a.reason ?? (a.ai_interaction_id == null && <span className="muted">—</span>)}
                {a.ai_interaction_id != null && (
                  <>
                    {' '}
                    <Link to={`/ai/interactions/${a.ai_interaction_id}`} title="Applied from an AI proposal">
                      <Badge tone="info">AI #{a.ai_interaction_id}</Badge>
                    </Link>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ---- dialogs

function OrderDialog({ order: o, dialog, onClose }: { order: OrderDetail; dialog: Dialog; onClose: () => void }) {
  switch (dialog.kind) {
    case 'confirm':
      return <ConfirmDialog order={o} onClose={onClose} />
    case 'cancel':
      return <CancelDialog order={o} onClose={onClose} />
    case 'edit':
      return <EditOrderDialog order={o} onClose={onClose} />
    case 'addLine':
      return <AddLineDialog order={o} onClose={onClose} />
    case 'deleteDraft':
      return <DeleteDraftDialog order={o} onClose={onClose} />
    case 'editLine':
      return <EditLineDialog order={o} line={dialog.line} onClose={onClose} />
    case 'release':
      return <ReleaseDialog order={o} line={dialog.line} onClose={onClose} />
    case 'override':
      return <OverrideDialog order={o} line={dialog.line} onClose={onClose} />
    case 'reassign':
      return <ReassignDialog order={o} line={dialog.line} onClose={onClose} />
    case 'deleteLine':
      return <DeleteLineDialog order={o} line={dialog.line} onClose={onClose} />
  }
}

interface DP {
  order: OrderDetail
  onClose: () => void
}

function ConfirmDialog({ order: o, onClose }: DP) {
  const [confirm] = useConfirmOrderMutation()
  const args = { id: o.id, expected_version: o.version }
  return (
    <ActionDialog
      title={`Confirm ${o.order_number}`}
      onClose={onClose}
      inputsKey=""
      canSubmit
      applyLabel="Confirm order"
      successMessage={`${o.order_number} confirmed.`}
      preview={() => confirm({ ...args, dryRun: true }).unwrap()}
      apply={() => confirm(args).unwrap()}
    >
      <div className="consequence">
        Confirming <strong>reserves supply</strong> for this order by priority and computes promise dates. Lower-priority orders
        for the same SKUs can be <strong>pushed later</strong>. Preview to see who is affected.
      </div>
    </ActionDialog>
  )
}

function CancelDialog({ order: o, onClose }: DP) {
  const [cancel] = useCancelOrderMutation()
  const [reason, setReason] = useState('')
  const args = { id: o.id, body: { reason: reason.trim(), expected_version: o.version } }
  return (
    <ActionDialog
      title={`Cancel ${o.order_number}`}
      onClose={onClose}
      inputsKey={reason}
      canSubmit={!!reason.trim()}
      danger
      applyLabel="Cancel order"
      successMessage={`${o.order_number} canceled.`}
      preview={() => cancel({ ...args, dryRun: true }).unwrap()}
      apply={() => cancel(args).unwrap()}
    >
      <div className="consequence">
        <strong>{plural(o.lines.filter((l) => !l.deleted).reduce((n, l) => n + l.open_qty, 0), 'open unit')}</strong> go back to supply and
        other orders are re-planned (some may get earlier promises). Shipped quantity is not affected. This cannot be undone.
      </div>
      <Field label="Reason">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} autoFocus />
      </Field>
    </ActionDialog>
  )
}

function DeleteDraftDialog({ order: o, onClose }: DP) {
  const [del] = useDeleteDraftOrderMutation()
  const navigate = useNavigate()
  return (
    <ActionDialog
      title={`Delete draft ${o.order_number}`}
      onClose={onClose}
      inputsKey=""
      canSubmit
      danger
      applyLabel="Delete draft"
      successMessage="Draft deleted."
      apply={async () => {
        await del({ id: o.id, expected_version: o.version }).unwrap()
        navigate('/orders')
      }}
    >
      <div className="consequence">Drafts hold no stock, so deleting one does not affect any other order. This cannot be undone.</div>
    </ActionDialog>
  )
}

function EditOrderDialog({ order: o, onClose }: DP) {
  const [update] = useUpdateOrderMutation()
  const { locations } = useLookups()
  const [customer, setCustomer] = useState(o.customer_name)
  const [priority, setPriority] = useState<Priority>(o.priority)
  const [requested, setRequested] = useState(o.requested_ship_date ?? '')
  const [prefLoc, setPrefLoc] = useState(o.preferred_location_id ? String(o.preferred_location_id) : '')

  const body: Parameters<typeof update>[0]['body'] = { expected_version: o.version }
  if (customer.trim() !== o.customer_name) body.customer_name = customer.trim()
  if (priority !== o.priority) body.priority = priority
  if ((requested || null) !== o.requested_ship_date) body.requested_ship_date = requested || null
  const pl = prefLoc ? Number(prefLoc) : null
  if (pl !== o.preferred_location_id) body.preferred_location_id = pl
  const changed = Object.keys(body).length > 1

  return (
    <ActionDialog
      title={`Edit ${o.order_number}`}
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={changed && !!customer.trim()}
      applyLabel="Save changes"
      successMessage="Order updated."
      preview={o.status === 'DRAFT' ? undefined : () => update({ id: o.id, body, dryRun: true }).unwrap()}
      apply={() => update({ id: o.id, body }).unwrap()}
    >
      <Field label="Customer">
        <input value={customer} onChange={(e) => setCustomer(e.target.value)} />
      </Field>
      <Field label="Priority" hint="Changing priority re-ranks this order against others for the same SKUs.">
        <select value={priority} onChange={(e) => setPriority(e.target.value as Priority)}>
          <option>HIGH</option>
          <option>MED</option>
          <option>LOW</option>
        </select>
      </Field>
      <Field label="Requested ship date">
        <input type="date" value={requested} onChange={(e) => setRequested(e.target.value)} />
      </Field>
      <Field label="Preferred location">
        <select value={prefLoc} onChange={(e) => setPrefLoc(e.target.value)}>
          <option value="">Any</option>
          {locations.map((l) => (
            <option key={l.id} value={l.id}>
              {l.code}
            </option>
          ))}
        </select>
      </Field>
    </ActionDialog>
  )
}

function AddLineDialog({ order: o, onClose }: DP) {
  const [add] = useAddLineMutation()
  const { skus, locations } = useLookups()
  const [sku, setSku] = useState('')
  const [qty, setQty] = useState('')
  const [loc, setLoc] = useState('')
  const body = { expected_version: o.version, sku_id: Number(sku), qty: Number(qty), preferred_location_id: loc ? Number(loc) : null }
  const ok = !!sku && Number.isInteger(body.qty) && body.qty > 0
  return (
    <ActionDialog
      title="Add line"
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={ok}
      applyLabel="Add line"
      successMessage="Line added."
      preview={o.status === 'DRAFT' ? undefined : () => add({ id: o.id, body, dryRun: true }).unwrap()}
      apply={() => add({ id: o.id, body }).unwrap()}
    >
      <Field label="SKU">
        <select value={sku} onChange={(e) => setSku(e.target.value)} autoFocus>
          <option value="">Select SKU…</option>
          {skus
            .filter((s) => s.is_active)
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.sku_code} — {s.name}
              </option>
            ))}
        </select>
      </Field>
      <Field label="Quantity">
        <input type="number" min={1} step={1} value={qty} onChange={(e) => setQty(e.target.value)} />
      </Field>
      <Field label="Preferred location">
        <select value={loc} onChange={(e) => setLoc(e.target.value)}>
          <option value="">Order default</option>
          {locations.map((l) => (
            <option key={l.id} value={l.id}>
              {l.code}
            </option>
          ))}
        </select>
      </Field>
    </ActionDialog>
  )
}

interface LP extends DP {
  line: OrderLine
}

function EditLineDialog({ order: o, line: l, onClose }: LP) {
  const [update] = useUpdateLineMutation()
  const { locations } = useLookups()
  const [qty, setQty] = useState(String(l.qty))
  const [loc, setLoc] = useState(l.preferred_location_id ? String(l.preferred_location_id) : '')
  const body: { expected_version: number; qty?: number; preferred_location_id?: number | null } = { expected_version: o.version }
  if (Number(qty) !== l.qty) body.qty = Number(qty)
  const pl = loc ? Number(loc) : null
  if (pl !== l.preferred_location_id) body.preferred_location_id = pl
  const minQty = l.released_qty + l.shipped_qty
  const ok = Object.keys(body).length > 1 && Number.isInteger(Number(qty)) && Number(qty) > 0
  return (
    <ActionDialog
      title={`Edit line ${l.line_no} (${l.sku_code})`}
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={ok}
      applyLabel="Save line"
      successMessage="Line updated."
      preview={o.status === 'DRAFT' ? undefined : () => update({ id: o.id, lineId: l.id, body, dryRun: true }).unwrap()}
      apply={() => update({ id: o.id, lineId: l.id, body }).unwrap()}
    >
      <Field label="Quantity" hint={minQty > 0 ? `Cannot go below ${minQty} (already released or shipped).` : undefined}>
        <input type="number" min={Math.max(1, minQty)} step={1} value={qty} onChange={(e) => setQty(e.target.value)} autoFocus />
      </Field>
      <Field label="Preferred location">
        <select value={loc} onChange={(e) => setLoc(e.target.value)}>
          <option value="">Order default</option>
          {locations.map((x) => (
            <option key={x.id} value={x.id}>
              {x.code}
            </option>
          ))}
        </select>
      </Field>
    </ActionDialog>
  )
}

function ReleaseDialog({ order: o, line: l, onClose }: LP) {
  const [release] = useReleaseLineMutation()
  const { locCode } = useLookups()
  const [qty, setQty] = useState(String(l.allocated_qty))
  const [reason, setReason] = useState('')
  const n = Number(qty)
  const body = { qty: n, reason: reason.trim() || undefined, expected_version: o.version }
  const idemKey = useIdempotencyKey(body)
  return (
    <ActionDialog
      title={`Release line ${l.line_no} to ship`}
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={Number.isInteger(n) && n > 0 && n <= l.allocated_qty}
      applyLabel="Release"
      successMessage={`Released ${n} units.`}
      preview={() => release({ id: o.id, lineId: l.id, body, dryRun: true }).unwrap()}
      apply={() => release({ id: o.id, lineId: l.id, body, idempotencyKey: idemKey }).unwrap()}
    >
      <div className="consequence">
        Releasing <strong>hard-reserves</strong> stock at {locCode(l.planned_location_id)} so it can ship; the engine will not
        reassign it. Up to <strong>{l.allocated_qty}</strong> units are on hand for this line; a smaller quantity creates a partial
        shipment.
      </div>
      <Field label="Quantity">
        <input type="number" min={1} max={l.allocated_qty} step={1} value={qty} onChange={(e) => setQty(e.target.value)} autoFocus />
      </Field>
      <Field label="Note (optional)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </Field>
    </ActionDialog>
  )
}

function OverrideDialog({ order: o, line: l, onClose }: LP) {
  const [setOverride] = useSetOverrideMutation()
  const [date, setDate] = useState(l.override_date ?? l.promised_date ?? '')
  const [reason, setReason] = useState('')
  const body = { override_date: date, reason: reason.trim(), expected_version: o.version }
  const tooEarly = !!date && (!l.promised_date || date < l.promised_date)
  return (
    <ActionDialog
      title={`Override promise for line ${l.line_no}`}
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={!!date && !!reason.trim()}
      applyLabel="Set override"
      successMessage="Promise overridden."
      preview={() => setOverride({ id: o.id, lineId: l.id, body, dryRun: true }).unwrap()}
      apply={() => setOverride({ id: o.id, lineId: l.id, body }).unwrap()}
    >
      <div className="consequence">
        The computed promise is <strong>{fmtDate(l.promised_date)}</strong>. An override changes the date shown to the customer;
        it does not move stock.
      </div>
      <Field label="Promise date">
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} autoFocus />
      </Field>
      {tooEarly && (
        <div className="alert alert-warn" role="note">
        This is earlier than supply supports. It will be flagged as an unsupported override.
      </div>
      )}
      <Field label="Reason (required)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </Field>
    </ActionDialog>
  )
}

function ReassignDialog({ order: o, line: l, onClose }: LP) {
  const [reassign] = useReassignLineMutation()
  const { locations, locCode } = useLookups()
  const [loc, setLoc] = useState('')
  const [reason, setReason] = useState('')
  const [force, setForce] = useState(false)
  const body = { location_id: Number(loc), reason: reason.trim(), expected_version: o.version, force }
  return (
    <ActionDialog
      title={`Reassign line ${l.line_no}`}
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={!!loc && !!reason.trim()}
      applyLabel="Reassign"
      successMessage="Line reassigned."
      preview={() => reassign({ id: o.id, lineId: l.id, body, dryRun: true }).unwrap()}
      apply={() => reassign({ id: o.id, lineId: l.id, body }).unwrap()}
    >
      <div className="consequence">
        Sets this line's location preference and re-plans it there. Current promise:{' '}
        <strong>
          {fmtDate(l.promised_date)} from {locCode(l.planned_location_id)}
        </strong>
        . Preview to see the new date and any orders that move.
      </div>
      <Field label="New location">
        <select value={loc} onChange={(e) => setLoc(e.target.value)} autoFocus>
          <option value="">Select…</option>
          {locations
            .filter((x) => x.is_active && x.id !== l.planned_location_id)
            .map((x) => (
              <option key={x.id} value={x.id}>
                {x.code} — {x.name}
              </option>
            ))}
        </select>
      </Field>
      <Field label="Reason (required)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </Field>
      <label className="check">
        <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} /> Allow a later promise date
      </label>
    </ActionDialog>
  )
}

function DeleteLineDialog({ order: o, line: l, onClose }: LP) {
  const [del] = useDeleteLineMutation()
  const args = { id: o.id, lineId: l.id, expected_version: o.version }
  return (
    <ActionDialog
      title={`Remove line ${l.line_no}`}
      onClose={onClose}
      inputsKey=""
      canSubmit
      danger
      applyLabel="Remove line"
      successMessage="Line removed."
      preview={o.status === 'DRAFT' ? undefined : () => del({ ...args, dryRun: true }).unwrap()}
      apply={() => del(args).unwrap()}
    >
      <div className="consequence">
        Removes <strong>{plural(l.open_qty, 'open unit')}</strong> of {l.sku_code}. Supply it held goes back to other orders.
      </div>
    </ActionDialog>
  )
}
