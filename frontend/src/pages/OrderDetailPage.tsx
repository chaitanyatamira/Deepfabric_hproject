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
import { DataState } from '../components/DataState'
import { ExceptionsTable } from '../components/ExceptionsTable'
import { BasisBadge, Badge, PriorityBadge, RiskMeter, StatusBadge } from '../components/ui'
import { parseError } from '../lib/errors'
import { fmtDate, fmtDateTime, relDays } from '../lib/format'
import { useIdempotencyKey, useToast } from '../lib/hooks'
import { useLookups } from '../lib/lookups'

type Dialog =
  | { kind: 'confirm' | 'cancel' | 'edit' | 'addLine' | 'deleteDraft' }
  | { kind: 'editLine' | 'release' | 'override' | 'reassign' | 'deleteLine'; line: OrderLine }

type Tab = 'lines' | 'timeline' | 'audit'

export function OrderDetailPage() {
  const id = Number(useParams().id)
  const { data: order, isLoading, error, refetch } = useOrderQuery(id)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [tab, setTab] = useState<Tab>('lines')

  return (
    <div className="page">
      <p className="crumbs">
        <Link to="/orders">← Orders</Link>
      </p>
      <DataState isLoading={isLoading} error={error} onRetry={refetch}>
        {order && (
          <>
            <OrderHeader order={order} onAction={setDialog} />
            {order.exceptions.length > 0 && (
              <section className="card">
                <h2>Exceptions</h2>
                <ExceptionsTable items={order.exceptions} showOrder={false} />
              </section>
            )}
            {order.status !== 'DRAFT' && (
              <AiSummaryPanel order={order} onOpen={(kind, line) => setDialog({ kind, line })} />
            )}
            <nav className="tabs" role="tablist">
              {(['lines', 'timeline', 'audit'] as Tab[]).map((t) => (
                <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)}>
                  {t === 'lines' ? 'Lines & shipments' : t === 'timeline' ? 'Supply timeline' : 'History'}
                </button>
              ))}
            </nav>
            {tab === 'lines' && <LinesSection order={order} onAction={setDialog} />}
            {tab === 'timeline' && <TimelineSection orderId={order.id} />}
            {tab === 'audit' && <AuditSection orderId={order.id} />}
            {dialog && <OrderDialog order={order} dialog={dialog} onClose={() => setDialog(null)} />}
          </>
        )}
      </DataState>
    </div>
  )
}

const isOpen = (o: OrderDetail) => o.status === 'CONFIRMED' || o.status === 'FULFILLING'
const isEditable = (o: OrderDetail) => o.status === 'DRAFT' || isOpen(o)

function OrderHeader({ order: o, onAction }: { order: OrderDetail; onAction: (d: Dialog) => void }) {
  const { locCode } = useLookups()
  const late = o.requested_ship_date && o.promised_date && o.promised_date > o.requested_ship_date
  return (
    <header className="card order-head">
      <div className="order-title">
        <h1>{o.order_number}</h1>
        <StatusBadge status={o.status} />
        <PriorityBadge priority={o.priority} />
      </div>
      <dl className="facts">
        <div>
          <dt>Customer</dt>
          <dd>{o.customer_name}</dd>
        </div>
        <div>
          <dt>Requested ship</dt>
          <dd>{fmtDate(o.requested_ship_date)}</dd>
        </div>
        <div>
          <dt>Promised (all lines)</dt>
          <dd className={late ? 'text-bad' : ''}>
            {o.promised_date ? `${fmtDate(o.promised_date)} (${relDays(o.promised_date)})` : isOpen(o) ? 'No date' : '—'}
          </dd>
        </div>
        <div>
          <dt>Preferred location</dt>
          <dd>{o.preferred_location_id ? locCode(o.preferred_location_id) : 'Any'}</dd>
        </div>
        <div>
          <dt>Risk</dt>
          <dd>
            <RiskMeter score={o.risk_score} />
          </dd>
        </div>
        <div>
          <dt>Confirmed</dt>
          <dd>{fmtDateTime(o.confirmed_at)}</dd>
        </div>
      </dl>
      {o.cancel_reason && <p className="muted">Canceled: {o.cancel_reason}</p>}
      <div className="actions">
        {o.status === 'DRAFT' && (
          <>
            <button className="btn btn-primary" disabled={!o.lines.some((l) => !l.deleted)} onClick={() => onAction({ kind: 'confirm' })}>
              Confirm order
            </button>
            <button className="btn btn-danger" onClick={() => onAction({ kind: 'deleteDraft' })}>
              Delete draft
            </button>
          </>
        )}
        {isEditable(o) && (
          <>
            <button className="btn" onClick={() => onAction({ kind: 'edit' })}>
              Edit order
            </button>
            <button className="btn" onClick={() => onAction({ kind: 'addLine' })}>
              Add line
            </button>
          </>
        )}
        {isOpen(o) && (
          <button className="btn btn-danger" onClick={() => onAction({ kind: 'cancel' })}>
            Cancel order
          </button>
        )}
      </div>
    </header>
  )
}

function LinesSection({ order: o, onAction }: { order: OrderDetail; onAction: (d: Dialog) => void }) {
  const { locCode } = useLookups()
  const [expanded, setExpanded] = useState<number | null>(null)
  const [clearOverride] = useClearOverrideMutation()
  const [ship] = useShipShipmentMutation()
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
  const doShip = async (shipmentId: number) => {
    try {
      await ship(shipmentId).unwrap()
      toast('success', 'Shipment marked shipped.')
    } catch (e) {
      toast('error', parseError(e).message)
    }
  }

  return (
    <>
      <section className="card">
        <DataState isLoading={false} isEmpty={lines.length === 0} empty="This order has no lines. Add one to plan it.">
          <div className="table-wrap">
            <table className="table" aria-label="Lines">
              <thead>
                <tr>
                  <th>#</th>
                  <th>SKU</th>
                  <th>Qty</th>
                  <th>Open</th>
                  <th>Location</th>
                  <th title="Covered by stock on hand / by inbound receipts / not covered">On hand · Inbound · Short</th>
                  <th>Promise</th>
                  <th>Basis</th>
                  <th />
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
          {removed.length > 0 && <p className="muted small">{removed.length} removed line(s) hidden.</p>}
        </DataState>
      </section>

      <section className="card">
        <h2>Shipments</h2>
        <DataState isLoading={false} isEmpty={o.shipments.length === 0} empty="Nothing released yet.">
          <table className="table compact" aria-label="Shipments">
            <thead>
              <tr>
                <th>ID</th>
                <th>Line</th>
                <th>Location</th>
                <th>Qty</th>
                <th>Status</th>
                <th>Released</th>
                <th>Shipped</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {o.shipments.map((s) => (
                <tr key={s.id}>
                  <td>{s.id}</td>
                  <td>{o.lines.find((l) => l.id === s.order_line_id)?.line_no ?? s.order_line_id}</td>
                  <td>{locCode(s.location_id)}</td>
                  <td>{s.qty}</td>
                  <td>
                    <Badge tone={s.status === 'SHIPPED' ? 'good' : s.status === 'CANCELED' ? 'muted' : 'info'}>{s.status}</Badge>
                  </td>
                  <td>{fmtDateTime(s.released_at)}</td>
                  <td>{fmtDateTime(s.shipped_at)}</td>
                  <td>
                    {s.status === 'RELEASED' && (
                      <button className="btn btn-small" onClick={() => doShip(s.id)}>
                        Mark shipped
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </DataState>
      </section>
    </>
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
  return (
    <>
      <tr>
        <td>{l.line_no}</td>
        <td>
          <Link to={`/skus/${l.sku_id}`}>{l.sku_code ?? `#${l.sku_id}`}</Link>
        </td>
        <td>
          {l.qty}
          {(l.shipped_qty > 0 || l.released_qty > 0) && (
            <div className="muted small">
              {l.released_qty} released · {l.shipped_qty} shipped
            </div>
          )}
        </td>
        <td>{l.open_qty}</td>
        <td>
          {planned ? locCode(l.planned_location_id) : '—'}
          {l.preferred_location_id && <div className="muted small">pref {locCode(l.preferred_location_id)}</div>}
        </td>
        <td>
          {planned ? (
            <span className="qty-split">
              <span className="text-good">{l.allocated_qty}</span> · <span className="text-info">{l.pegged_qty}</span> ·{' '}
              <span className={l.short_qty ? 'text-bad' : ''}>{l.short_qty}</span>
            </span>
          ) : (
            '—'
          )}
        </td>
        <td>
          {l.override_date ? (
            <span title={`Manual override: ${l.override_reason ?? ''}. Computed: ${fmtDate(l.promised_date)}`}>
              <strong>{fmtDate(l.override_date)}</strong> <Badge tone="accent">override</Badge>
              <div className="muted small">computed {fmtDate(l.promised_date)}</div>
            </span>
          ) : planned ? (
            l.promised_date ? (
              fmtDate(l.promised_date)
            ) : (
              <span className="text-bad">No date</span>
            )
          ) : (
            '—'
          )}
        </td>
        <td>{planned ? <BasisBadge basis={l.promise_basis} /> : '—'}</td>
        <td className="row-actions">
          {planned && (
            <button className="btn btn-small" aria-expanded={expanded} onClick={onToggle}>
              {expanded ? 'Hide' : 'Why?'}
            </button>
          )}
          {editable && (
            <details className="menu">
              <summary className="btn btn-small">Actions</summary>
              <div className="menu-items">
                <button onClick={() => onAction({ kind: 'editLine', line: l })}>Change quantity / location</button>
                {open && l.allocated_qty > 0 && <button onClick={() => onAction({ kind: 'release', line: l })}>Release to ship</button>}
                {open && <button onClick={() => onAction({ kind: 'reassign', line: l })}>Reassign location</button>}
                {open && <button onClick={() => onAction({ kind: 'override', line: l })}>Override promise</button>}
                {open && l.override_date && <button onClick={onClearOverride}>Clear override</button>}
                <button className="danger" onClick={() => onAction({ kind: 'deleteLine', line: l })}>
                  Remove line
                </button>
              </div>
            </details>
          )}
        </td>
      </tr>
      {expanded && (
        <tr className="detail-row">
          <td colSpan={9}>
            <p>
              <strong>Why this date:</strong> {l.promise_reason ?? 'No explanation recorded.'}
            </p>
            {l.override_reason && (
              <p>
                <strong>Override reason:</strong> {l.override_reason}
              </p>
            )}
            {l.pegs.length > 0 ? (
              <table className="table compact" aria-label={`Supply for line ${l.line_no}`}>
                <thead>
                  <tr>
                    <th>Source</th>
                    <th>Location</th>
                    <th>Qty</th>
                    <th>Available</th>
                  </tr>
                </thead>
                <tbody>
                  {l.pegs.map((p, i) => (
                    <tr key={i}>
                      <td>{p.source_type === 'ON_HAND' ? 'Stock on hand' : `Receipt ${p.receipt_number ?? p.receipt_id}`}</td>
                      <td>{locCode(p.location_id)}</td>
                      <td>{p.qty}</td>
                      <td>{fmtDate(p.available_date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted">No supply is assigned to this line.</p>
            )}
          </td>
        </tr>
      )}
    </>
  )
}

function TimelineSection({ orderId }: { orderId: number }) {
  const { data, isLoading, error, refetch } = useTimelineQuery(orderId)
  return (
    <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.length === 0} empty="No planned lines to show.">
      {data?.map((sec) => (
        <section className="card" key={sec.line_id}>
          <h3>
            {sec.sku_code} at {sec.location_code ?? '—'} <span className="muted small">line #{sec.line_id}</span>
          </h3>
          <div className="timeline-grid">
            <table className="table compact" aria-label="Supply and demand events">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Event</th>
                  <th>Qty</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {sec.events.map((e, i) => (
                  <tr key={i} className={e.this_order ? 'highlight' : ''}>
                    <td>{e.at ? fmtDateTime(e.at) : fmtDate(e.date)}</td>
                    <td>
                      <Badge tone={e.kind === 'DEMAND' ? (e.this_order ? 'accent' : 'neutral') : e.kind === 'RECEIPT' ? 'info' : e.kind === 'ON_HAND' ? 'good' : 'muted'}>
                        {e.kind}
                      </Badge>
                    </td>
                    <td>{e.qty ?? ''}</td>
                    <td>
                      {e.ref && <strong>{e.ref} </strong>}
                      {e.detail}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <AtpTable points={sec.atp} />
          </div>
        </section>
      ))}
    </DataState>
  )
}

export function AtpTable({ points, caption }: { points: { date: string; cumulative_supply: number; cumulative_allocated: number; atp: number }[]; caption?: string }) {
  if (!points.length) return <p className="muted">No ATP data.</p>
  return (
    <table className="table compact" aria-label={caption ?? 'Available to promise'}>
      <thead>
        <tr>
          <th>From</th>
          <th>Supply (cum.)</th>
          <th>Committed (cum.)</th>
          <th>ATP</th>
        </tr>
      </thead>
      <tbody>
        {points.map((p) => (
          <tr key={p.date}>
            <td>{fmtDate(p.date)}</td>
            <td>{p.cumulative_supply}</td>
            <td>{p.cumulative_allocated}</td>
            <td className={p.atp === 0 ? 'text-bad' : 'text-good'}>
              <strong>{p.atp}</strong>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function AuditSection({ orderId }: { orderId: number }) {
  const { data, isLoading, error, refetch } = useAuditQuery({ order_id: orderId, limit: 100 })
  return (
    <section className="card">
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.items.length === 0} empty="No history yet.">
        <AuditList entries={data?.items ?? []} />
      </DataState>
    </section>
  )
}

export function AuditList({ entries }: { entries: import('../api/types').AuditEntry[] }) {
  return (
    <table className="table compact" aria-label="Audit log">
      <thead>
        <tr>
          <th>When</th>
          <th>Who</th>
          <th>Action</th>
          <th>Entity</th>
          <th>Reason</th>
        </tr>
      </thead>
      <tbody>
        {entries.map((a) => (
          <tr key={a.id}>
            <td>{fmtDateTime(a.occurred_at)}</td>
            <td>{a.actor_type === 'SYSTEM' ? <span className="muted">system</span> : `user ${a.actor_id ?? ''}`}</td>
            <td>
              <code>{a.action}</code>
            </td>
            <td>
              {a.entity_type} #{a.entity_id}
            </td>
            <td>
              {a.reason ?? ''}
              {a.ai_interaction_id != null && (
                <>
                  {' '}
                  <Link to={`/ai/interactions/${a.ai_interaction_id}`} title="Applied from an AI proposal">
                    <Badge tone="accent">AI #{a.ai_interaction_id}</Badge>
                  </Link>
                </>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// ---------------------------------------------------------------------------------------------- dialogs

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
      <p>
        Confirming reserves supply for this order by priority and computes promise dates. Lower-priority orders can be pushed
        later. Preview to see who is affected.
      </p>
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
      <p>Open quantity is released back to supply and other orders are re-planned. Shipped quantity is not affected.</p>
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
      <p>Drafts hold no stock, so deleting one does not affect any other order. This cannot be undone.</p>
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
      <p>
        Releasing hard-reserves stock at {locCode(l.planned_location_id)}. Up to{' '}
        {l.allocated_qty} units are on hand for this line; a smaller quantity creates a partial shipment.
      </p>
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
      <p>
        The computed promise is <strong>{fmtDate(l.promised_date)}</strong>. An override changes the date shown to the customer;
        it does not move stock.
      </p>
      <Field label="Promise date">
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} autoFocus />
      </Field>
      {tooEarly && (
        <p className="text-warn small">This is earlier than supply supports — it will be flagged as an unsupported override.</p>
      )}
      <Field label="Reason (required)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </Field>
    </ActionDialog>
  )
}

function ReassignDialog({ order: o, line: l, onClose }: LP) {
  const [reassign] = useReassignLineMutation()
  const { locations } = useLookups()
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
      <p>Sets this line's location preference and re-plans it there. The current promise is {fmtDate(l.promised_date)}.</p>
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
      <p>
        Removes {l.open_qty} open units of {l.sku_code}. Supply it held goes back to other orders.
      </p>
    </ActionDialog>
  )
}
