import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useAtpQuery, useBalancesQuery, useCreateSkuMutation, useReceiptsQuery, useSkuQuery, useSkusQuery, useUpdateSkuMutation } from '../api/api'
import type { Sku } from '../api/types'
import { ActionDialog, Field } from '../components/ActionDialog'
import { DataState } from '../components/DataState'
import { Badge, StatusBadge } from '../components/ui'
import { fmtDateTime } from '../lib/format'
import { useIdempotencyKey } from '../lib/hooks'
import { useLookups } from '../lib/lookups'
import { AtpTable } from './OrderDetailPage'

export function SkusPage() {
  const [q, setQ] = useState('')
  const [showInactive, setShowInactive] = useState(false)
  const { data, isLoading, error, refetch } = useSkusQuery({ q: q || undefined, include_inactive: showInactive })
  const [dialog, setDialog] = useState<{ sku?: Sku } | null>(null)
  return (
    <div className="page">
      <header className="page-head">
        <h1>SKUs</h1>
        <button className="btn btn-primary" onClick={() => setDialog({})}>
          New SKU
        </button>
      </header>
      <section className="filters">
        <input type="search" placeholder="Search code or name" aria-label="Search SKUs" value={q} onChange={(e) => setQ(e.target.value)} />
        <label className="check">
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} /> Show inactive
        </label>
      </section>
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.length === 0} empty="No SKUs found.">
        <table className="table" aria-label="SKUs">
          <thead>
            <tr>
              <th>Code</th>
              <th>Name</th>
              <th>UoM</th>
              <th>Lead time</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data?.map((s) => (
              <tr key={s.id} className={s.is_active ? '' : 'dim'}>
                <td>
                  <Link to={`/skus/${s.id}`}>{s.sku_code}</Link>
                </td>
                <td>{s.name}</td>
                <td>{s.uom ?? ''}</td>
                <td>{s.lead_time_days == null ? <span className="muted">none</span> : `${s.lead_time_days} days`}</td>
                <td>{s.is_active ? <Badge tone="good">active</Badge> : <Badge tone="muted">inactive</Badge>}</td>
                <td>
                  <button className="btn btn-small" onClick={() => setDialog({ sku: s })}>
                    Edit
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </DataState>
      {dialog && <SkuDialog sku={dialog.sku} onClose={() => setDialog(null)} />}
    </div>
  )
}

function SkuDialog({ sku, onClose }: { sku?: Sku; onClose: () => void }) {
  const [create] = useCreateSkuMutation()
  const [update] = useUpdateSkuMutation()
  const [code, setCode] = useState(sku?.sku_code ?? '')
  const [name, setName] = useState(sku?.name ?? '')
  const [uom, setUom] = useState(sku?.uom ?? '')
  const [lead, setLead] = useState(sku?.lead_time_days == null ? '' : String(sku.lead_time_days))
  const [active, setActive] = useState(sku?.is_active ?? true)
  const leadVal = lead === '' ? null : Number(lead)
  const createBody = { sku_code: code.trim(), name: name.trim(), uom: uom.trim() || null, lead_time_days: leadVal }
  const idemKey = useIdempotencyKey(createBody)
  const validLead = leadVal === null || (Number.isInteger(leadVal) && leadVal >= 0)
  return (
    <ActionDialog
      title={sku ? `Edit ${sku.sku_code}` : 'New SKU'}
      onClose={onClose}
      inputsKey=""
      canSubmit={!!code.trim() && !!name.trim() && validLead}
      applyLabel={sku ? 'Save' : 'Create'}
      successMessage={sku ? 'SKU updated.' : 'SKU created.'}
      apply={() =>
        sku
          ? update({
              id: sku.id,
              body: { expected_version: sku.version, name: name.trim(), uom: uom.trim() || null, lead_time_days: leadVal, is_active: active },
            }).unwrap()
          : create({ idempotencyKey: idemKey, body: createBody }).unwrap()
      }
    >
      <Field label="SKU code">
        <input value={code} onChange={(e) => setCode(e.target.value)} disabled={!!sku} autoFocus={!sku} />
      </Field>
      <Field label="Name">
        <input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Unit of measure">
        <input value={uom} onChange={(e) => setUom(e.target.value)} maxLength={16} />
      </Field>
      <Field label="Supplier lead time (days)" hint="Used to estimate a promise when no stock or inbound covers demand. Leave blank if unknown.">
        <input type="number" min={0} step={1} value={lead} onChange={(e) => setLead(e.target.value)} />
      </Field>
      {sku && (
        <label className="check">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active
        </label>
      )}
      {sku && <p className="muted small">Changing lead time re-plans every open order for this SKU.</p>}
    </ActionDialog>
  )
}

export function SkuDetailPage() {
  const id = Number(useParams().id)
  const sku = useSkuQuery(id)
  const atp = useAtpQuery(id)
  const balances = useBalancesQuery({ sku_id: id })
  const receipts = useReceiptsQuery({ sku_id: id, status: ['PLANNED', 'IN_TRANSIT'], limit: 50 })
  const { locCode } = useLookups()
  return (
    <div className="page">
      <p className="crumbs">
        <Link to="/skus">← SKUs</Link>
      </p>
      <DataState isLoading={sku.isLoading} error={sku.error} onRetry={sku.refetch}>
        {sku.data && (
          <>
            <header className="page-head">
              <h1>
                {sku.data.sku_code} <span className="muted">{sku.data.name}</span>
              </h1>
              <Link className="btn" to={`/orders?sort=promised_date&sku_id=${id}`}>
                Orders for this SKU
              </Link>
            </header>
            <div className="grid-2">
              <section className="card">
                <h2>On hand</h2>
                <DataState isLoading={balances.isLoading} error={balances.error} isEmpty={balances.data?.length === 0} empty="No stock anywhere.">
                  <table className="table compact" aria-label="On hand by location">
                    <thead>
                      <tr>
                        <th>Location</th>
                        <th>On hand</th>
                        <th>Reserved</th>
                        <th>Free</th>
                      </tr>
                    </thead>
                    <tbody>
                      {balances.data?.map((b) => (
                        <tr key={b.location_id}>
                          <td>{locCode(b.location_id)}</td>
                          <td>{b.on_hand}</td>
                          <td>{b.hard_reserved}</td>
                          <td>{b.free_on_hand}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </DataState>
              </section>
              <section className="card">
                <h2>Inbound</h2>
                <DataState isLoading={receipts.isLoading} error={receipts.error} isEmpty={receipts.data?.items.length === 0} empty="Nothing inbound.">
                  <table className="table compact" aria-label="Inbound receipts">
                    <thead>
                      <tr>
                        <th>Receipt</th>
                        <th>Location</th>
                        <th>Qty</th>
                        <th>Arrives</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {receipts.data?.items.map((r) => (
                        <tr key={r.id}>
                          <td>{r.receipt_number}</td>
                          <td>{locCode(r.location_id)}</td>
                          <td>{r.quantity}</td>
                          <td>
                            {fmtDateTime(r.expected_arrival_time)} {r.is_delayed && <Badge tone="warn">delayed</Badge>}
                          </td>
                          <td>
                            <StatusBadge status={r.status} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </DataState>
              </section>
            </div>
            <section className="card">
              <h2>Available to promise</h2>
              <p className="muted small">
                How many more units could be promised from each date, after every confirmed order. A new order for more than the
                ATP on a date cannot ship by that date.
              </p>
              <DataState isLoading={atp.isLoading} error={atp.error} onRetry={atp.refetch} isEmpty={atp.data && Object.keys(atp.data.locations).length === 0} empty="No supply or demand at any location.">
                <div className="grid-2">
                  {atp.data &&
                    Object.entries(atp.data.locations).map(([loc, points]) => (
                      <div key={loc}>
                        <h3>{locCode(Number(loc))}</h3>
                        <AtpTable points={points} caption={`ATP at ${locCode(Number(loc))}`} />
                      </div>
                    ))}
                </div>
              </DataState>
            </section>
          </>
        )}
      </DataState>
    </div>
  )
}
