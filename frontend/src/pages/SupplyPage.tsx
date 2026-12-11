import { useState } from 'react'
import {
  useAdjustInventoryMutation,
  useBalancesQuery,
  useCancelReceiptMutation,
  useCreateReceiptMutation,
  useExpediteReceiptMutation,
  useReceiptsQuery,
  useReceiveReceiptMutation,
  useUpdateReceiptMutation,
} from '../api/api'
import type { Balance, Receipt, ReceiptStatus } from '../api/types'
import { ActionDialog, Field } from '../components/ActionDialog'
import { DataState } from '../components/DataState'
import { Pagination } from '../components/Pagination'
import { Badge, StatusBadge } from '../components/ui'
import { fmtDateTime, isoToLocalInput, localInputToIso } from '../lib/format'
import { useIdempotencyKey } from '../lib/hooks'
import { useLookups } from '../lib/lookups'

type Dialog =
  | { kind: 'new' }
  | { kind: 'edit' | 'expedite' | 'cancel' | 'receive'; r: Receipt }
  | { kind: 'adjust'; b?: Balance }

const ACTIVE: ReceiptStatus[] = ['PLANNED', 'IN_TRANSIT']
const LIMIT = 25

export function SupplyPage() {
  const { skus, locations, locCode, skuCode } = useLookups()
  const [statusSet, setStatusSet] = useState<'active' | 'all'>('active')
  const [skuId, setSkuId] = useState('')
  const [locId, setLocId] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [dialog, setDialog] = useState<Dialog | null>(null)

  const filters = { sku_id: skuId ? Number(skuId) : undefined, location_id: locId ? Number(locId) : undefined }
  const receipts = useReceiptsQuery({ ...filters, status: statusSet === 'active' ? ACTIVE : [], q: q || undefined, limit: LIMIT, offset })
  const balances = useBalancesQuery(filters)

  return (
    <div className="page">
      <header className="page-head">
        <h1>Supply</h1>
        <div className="actions">
          <button className="btn" onClick={() => setDialog({ kind: 'adjust' })}>
            Adjust stock
          </button>
          <button className="btn btn-primary" onClick={() => setDialog({ kind: 'new' })}>
            New receipt
          </button>
        </div>
      </header>

      <section className="filters">
        <label className="field inline">
          <span className="field-label">SKU</span>
          <select value={skuId} onChange={(e) => (setSkuId(e.target.value), setOffset(0))}>
            <option value="">All</option>
            {skus.map((s) => (
              <option key={s.id} value={s.id}>
                {s.sku_code}
              </option>
            ))}
          </select>
        </label>
        <label className="field inline">
          <span className="field-label">Location</span>
          <select value={locId} onChange={(e) => (setLocId(e.target.value), setOffset(0))}>
            <option value="">All</option>
            {locations.map((l) => (
              <option key={l.id} value={l.id}>
                {l.code}
              </option>
            ))}
          </select>
        </label>
      </section>

      <section className="card">
        <h2>On hand</h2>
        <DataState
          isLoading={balances.isLoading}
          error={balances.error}
          onRetry={balances.refetch}
          isEmpty={balances.data?.length === 0}
          empty="No stock recorded. Receive a receipt or adjust stock to add some."
        >
          <table className="table compact" aria-label="On-hand balances">
            <thead>
              <tr>
                <th>SKU</th>
                <th>Location</th>
                <th>On hand</th>
                <th title="Released to shipments, not yet shipped">Hard reserved</th>
                <th>Free</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {balances.data?.map((b) => (
                <tr key={`${b.sku_id}-${b.location_id}`}>
                  <td>{skuCode(b.sku_id)}</td>
                  <td>{locCode(b.location_id)}</td>
                  <td>{b.on_hand}</td>
                  <td>{b.hard_reserved}</td>
                  <td>
                    <strong>{b.free_on_hand}</strong>
                  </td>
                  <td>
                    <button className="btn btn-small" onClick={() => setDialog({ kind: 'adjust', b })}>
                      Adjust
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </DataState>
      </section>

      <section className="card">
        <div className="section-head">
          <h2>Receipts</h2>
          <div className="filters">
            <input type="search" placeholder="Receipt #" aria-label="Search receipts" value={q} onChange={(e) => (setQ(e.target.value), setOffset(0))} />
            <select aria-label="Receipt status" value={statusSet} onChange={(e) => (setStatusSet(e.target.value as 'active' | 'all'), setOffset(0))}>
              <option value="active">Inbound (planned + in transit)</option>
              <option value="all">All</option>
            </select>
          </div>
        </div>
        <DataState
          isLoading={receipts.isLoading}
          error={receipts.error}
          onRetry={receipts.refetch}
          isEmpty={receipts.data?.items.length === 0}
          empty="No receipts match."
        >
          <table className="table" aria-label="Receipts">
            <thead>
              <tr>
                <th>Receipt</th>
                <th>SKU</th>
                <th>Location</th>
                <th>Qty</th>
                <th>Status</th>
                <th>Expected arrival</th>
                <th title="Open order lines planned against this receipt">Lines depending</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {receipts.data?.items.map((r) => {
                const open = r.status === 'PLANNED' || r.status === 'IN_TRANSIT'
                return (
                  <tr key={r.id} className={open ? '' : 'dim'}>
                    <td>{r.receipt_number}</td>
                    <td>{skuCode(r.sku_id)}</td>
                    <td>{locCode(r.location_id)}</td>
                    <td>
                      {r.status === 'RECEIVED' && r.received_qty != null && r.received_qty !== r.quantity
                        ? `${r.received_qty} of ${r.quantity}`
                        : r.quantity}
                    </td>
                    <td>
                      <StatusBadge status={r.status} />
                    </td>
                    <td>
                      {fmtDateTime(r.expected_arrival_time)}
                      {r.is_delayed && open && (
                        <div>
                          <Badge tone="warn" title={`Originally ${fmtDateTime(r.original_expected_arrival)}`}>
                            delayed
                          </Badge>
                        </div>
                      )}
                    </td>
                    <td>{r.dependent_lines || ''}</td>
                    <td className="row-actions">
                      {open && (
                        <details className="menu">
                          <summary className="btn btn-small">Actions</summary>
                          <div className="menu-items">
                            <button onClick={() => setDialog({ kind: 'receive', r })}>Receive</button>
                            <button onClick={() => setDialog({ kind: 'edit', r })}>Edit date / qty / status</button>
                            <button onClick={() => setDialog({ kind: 'expedite', r })}>Expedite</button>
                            <button className="danger" onClick={() => setDialog({ kind: 'cancel', r })}>
                              Cancel receipt
                            </button>
                          </div>
                        </details>
                      )}
                      {r.status === 'CANCELED' && r.cancel_reason && <span className="muted small">{r.cancel_reason}</span>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {receipts.data && <Pagination total={receipts.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
        </DataState>
      </section>

      {dialog?.kind === 'new' && <NewReceiptDialog onClose={() => setDialog(null)} />}
      {dialog?.kind === 'edit' && <EditReceiptDialog r={dialog.r} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'expedite' && <ExpediteDialog r={dialog.r} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'cancel' && <CancelReceiptDialog r={dialog.r} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'receive' && <ReceiveDialog r={dialog.r} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'adjust' && <AdjustDialog b={dialog.b} onClose={() => setDialog(null)} />}
    </div>
  )
}

function NewReceiptDialog({ onClose }: { onClose: () => void }) {
  const [create] = useCreateReceiptMutation()
  const { skus, locations } = useLookups()
  const [num, setNum] = useState('')
  const [sku, setSku] = useState('')
  const [loc, setLoc] = useState('')
  const [qty, setQty] = useState('')
  const [eta, setEta] = useState('')
  const [status, setStatus] = useState<'PLANNED' | 'IN_TRANSIT'>('PLANNED')
  const ok = num.trim() && sku && loc && Number.isInteger(Number(qty)) && Number(qty) > 0 && eta
  const body = {
    receipt_number: num.trim(),
    sku_id: Number(sku),
    location_id: Number(loc),
    quantity: Number(qty),
    expected_arrival_time: eta ? localInputToIso(eta) : '',
    status,
  }
  const idemKey = useIdempotencyKey(body)
  return (
    <ActionDialog
      title="New receipt"
      onClose={onClose}
      inputsKey=""
      canSubmit={!!ok}
      applyLabel="Create receipt"
      successMessage={`Receipt ${num} created; affected orders re-planned.`}
      apply={() => create({ idempotencyKey: idemKey, body }).unwrap()}
    >
      <Field label="Receipt number">
        <input value={num} onChange={(e) => setNum(e.target.value)} maxLength={64} autoFocus />
      </Field>
      <Field label="SKU">
        <select value={sku} onChange={(e) => setSku(e.target.value)}>
          <option value="">Select…</option>
          {skus.map((s) => (
            <option key={s.id} value={s.id}>
              {s.sku_code} — {s.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Location">
        <select value={loc} onChange={(e) => setLoc(e.target.value)}>
          <option value="">Select…</option>
          {locations.map((l) => (
            <option key={l.id} value={l.id}>
              {l.code} — {l.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Quantity">
        <input type="number" min={1} step={1} value={qty} onChange={(e) => setQty(e.target.value)} />
      </Field>
      <Field label="Expected arrival" hint="Your local time.">
        <input type="datetime-local" value={eta} onChange={(e) => setEta(e.target.value)} />
      </Field>
      <Field label="Status">
        <select value={status} onChange={(e) => setStatus(e.target.value as 'PLANNED' | 'IN_TRANSIT')}>
          <option value="PLANNED">Planned</option>
          <option value="IN_TRANSIT">In transit</option>
        </select>
      </Field>
    </ActionDialog>
  )
}

function EditReceiptDialog({ r, onClose }: { r: Receipt; onClose: () => void }) {
  const [update] = useUpdateReceiptMutation()
  const [eta, setEta] = useState(isoToLocalInput(r.expected_arrival_time))
  const [qty, setQty] = useState(String(r.quantity))
  const [status, setStatus] = useState(r.status as 'PLANNED' | 'IN_TRANSIT')
  const [reason, setReason] = useState('')
  const body: { expected_version: number; expected_arrival_time?: string; quantity?: number; status?: 'PLANNED' | 'IN_TRANSIT'; reason?: string } = {
    expected_version: r.version,
  }
  if (eta && eta !== isoToLocalInput(r.expected_arrival_time)) body.expected_arrival_time = localInputToIso(eta)
  if (Number(qty) !== r.quantity) body.quantity = Number(qty)
  if (status !== r.status) body.status = status
  if (reason.trim()) body.reason = reason.trim()
  const changed = body.expected_arrival_time || body.quantity || body.status
  return (
    <ActionDialog
      title={`Edit receipt ${r.receipt_number}`}
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={!!changed && Number(qty) > 0}
      applyLabel="Save"
      successMessage="Receipt updated."
      preview={() => update({ id: r.id, body, dryRun: true }).unwrap()}
      apply={() => update({ id: r.id, body }).unwrap()}
    >
      <Field label="Expected arrival">
        <input type="datetime-local" value={eta} onChange={(e) => setEta(e.target.value)} autoFocus />
      </Field>
      <Field label="Quantity">
        <input type="number" min={1} step={1} value={qty} onChange={(e) => setQty(e.target.value)} />
      </Field>
      <Field label="Status">
        <select value={status} onChange={(e) => setStatus(e.target.value as 'PLANNED' | 'IN_TRANSIT')}>
          <option value="PLANNED">Planned</option>
          <option value="IN_TRANSIT">In transit</option>
        </select>
      </Field>
      <Field label="Reason (optional)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </Field>
      {r.dependent_lines > 0 && <p className="text-warn small">{r.dependent_lines} order line(s) depend on this receipt.</p>}
    </ActionDialog>
  )
}

function ExpediteDialog({ r, onClose }: { r: Receipt; onClose: () => void }) {
  const [expedite] = useExpediteReceiptMutation()
  const [eta, setEta] = useState('')
  const [reason, setReason] = useState('')
  const body = { new_arrival_time: eta ? localInputToIso(eta) : '', reason: reason.trim(), expected_version: r.version }
  const earlier = !!eta && new Date(localInputToIso(eta)) < new Date(r.expected_arrival_time)
  return (
    <ActionDialog
      title={`Expedite ${r.receipt_number}`}
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={earlier && !!reason.trim()}
      applyLabel="Expedite"
      successMessage="Receipt expedited."
      preview={() => expedite({ id: r.id, body, dryRun: true }).unwrap()}
      apply={() => expedite({ id: r.id, body }).unwrap()}
    >
      <p>Currently expected {fmtDateTime(r.expected_arrival_time)}. Choose an earlier arrival.</p>
      <Field label="New arrival">
        <input type="datetime-local" value={eta} onChange={(e) => setEta(e.target.value)} autoFocus />
      </Field>
      {eta && !earlier && <p className="text-bad small">Expediting must move the arrival earlier.</p>}
      <Field label="Reason (required)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </Field>
    </ActionDialog>
  )
}

function CancelReceiptDialog({ r, onClose }: { r: Receipt; onClose: () => void }) {
  const [cancel] = useCancelReceiptMutation()
  const [reason, setReason] = useState('')
  const body = { reason: reason.trim(), expected_version: r.version }
  return (
    <ActionDialog
      title={`Cancel receipt ${r.receipt_number}`}
      onClose={onClose}
      inputsKey={reason}
      canSubmit={!!reason.trim()}
      danger
      applyLabel="Cancel receipt"
      successMessage="Receipt canceled; dependent orders re-planned."
      preview={() => cancel({ id: r.id, body, dryRun: true }).unwrap()}
      apply={() => cancel({ id: r.id, body }).unwrap()}
    >
      {r.dependent_lines > 0 ? (
        <p className="text-warn">
          {r.dependent_lines} order line(s) are planned against this receipt. Preview to see their new promises.
        </p>
      ) : (
        <p>No orders depend on this receipt.</p>
      )}
      <Field label="Reason (required)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} autoFocus />
      </Field>
    </ActionDialog>
  )
}

function ReceiveDialog({ r, onClose }: { r: Receipt; onClose: () => void }) {
  const [receive] = useReceiveReceiptMutation()
  const [qty, setQty] = useState(String(r.quantity))
  const n = Number(qty)
  return (
    <ActionDialog
      title={`Receive ${r.receipt_number}`}
      onClose={onClose}
      inputsKey={qty}
      canSubmit={Number.isInteger(n) && n > 0}
      applyLabel="Receive"
      successMessage={`Received ${n} units.`}
      apply={() => receive({ id: r.id, received_qty: n === r.quantity ? undefined : n }).unwrap()}
    >
      <p>
        Adds the received quantity to on-hand stock. Receiving the same receipt twice is safe — the second attempt changes
        nothing.
      </p>
      <Field label="Quantity received" hint={`Expected ${r.quantity}. A different amount is recorded as received short/over.`}>
        <input type="number" min={1} step={1} value={qty} onChange={(e) => setQty(e.target.value)} autoFocus />
      </Field>
    </ActionDialog>
  )
}

function AdjustDialog({ b, onClose }: { b?: Balance; onClose: () => void }) {
  const [adjust] = useAdjustInventoryMutation()
  const { skus, locations } = useLookups()
  const [sku, setSku] = useState(b ? String(b.sku_id) : '')
  const [loc, setLoc] = useState(b ? String(b.location_id) : '')
  const [delta, setDelta] = useState('')
  const [reason, setReason] = useState('')
  const d = Number(delta)
  const body = {
    sku_id: Number(sku),
    location_id: Number(loc),
    delta: d,
    reason: reason.trim(),
    expected_version: b && String(b.sku_id) === sku && String(b.location_id) === loc ? b.version : undefined,
  }
  const idemKey = useIdempotencyKey(body)
  const ok = sku && loc && Number.isInteger(d) && d !== 0 && reason.trim() && (!b || b.on_hand + d >= b.hard_reserved)
  return (
    <ActionDialog
      title="Adjust stock"
      onClose={onClose}
      inputsKey={JSON.stringify(body)}
      canSubmit={!!ok}
      applyLabel="Apply adjustment"
      successMessage="Stock adjusted."
      preview={() => adjust({ body, dryRun: true }).unwrap()}
      apply={() => adjust({ body, idempotencyKey: idemKey }).unwrap()}
    >
      <Field label="SKU">
        <select value={sku} onChange={(e) => setSku(e.target.value)} disabled={!!b}>
          <option value="">Select…</option>
          {skus.map((s) => (
            <option key={s.id} value={s.id}>
              {s.sku_code}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Location">
        <select value={loc} onChange={(e) => setLoc(e.target.value)} disabled={!!b}>
          <option value="">Select…</option>
          {locations.map((l) => (
            <option key={l.id} value={l.id}>
              {l.code}
            </option>
          ))}
        </select>
      </Field>
      {b && (
        <p className="muted">
          Currently {b.on_hand} on hand ({b.hard_reserved} reserved for released shipments).
        </p>
      )}
      <Field label="Change" hint="Positive adds stock (e.g. found in cycle count), negative removes it (damage, shrink).">
        <input type="number" step={1} value={delta} onChange={(e) => setDelta(e.target.value)} autoFocus />
      </Field>
      {b && Number.isInteger(d) && b.on_hand + d < b.hard_reserved && (
        <p className="text-bad small">Cannot go below the {b.hard_reserved} units already released to shipments.</p>
      )}
      <Field label="Reason (required)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </Field>
    </ActionDialog>
  )
}
