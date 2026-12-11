import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  useBalancesQuery,
  useCreateLocationMutation,
  useLocationQuery,
  useLocationsQuery,
  useOrdersQuery,
  useReceiptsQuery,
  useUpdateLocationMutation,
} from '../api/api'
import type { Location } from '../api/types'
import { ActionDialog, Field } from '../components/ActionDialog'
import { DataState } from '../components/DataState'
import { Badge, ExceptionChip, PriorityBadge, StatusBadge } from '../components/ui'
import { fmtDate, fmtDateTime } from '../lib/format'
import { useIdempotencyKey } from '../lib/hooks'
import { useLookups } from '../lib/lookups'

export function LocationsPage() {
  const { data, isLoading, error, refetch } = useLocationsQuery()
  const [dialog, setDialog] = useState<{ loc?: Location } | null>(null)
  return (
    <div className="page">
      <header className="page-head">
        <h1>Locations</h1>
        <button className="btn btn-primary" onClick={() => setDialog({})}>
          New location
        </button>
      </header>
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.length === 0} empty="No locations yet.">
        <table className="table" aria-label="Locations">
          <thead>
            <tr>
              <th>Code</th>
              <th>Name</th>
              <th>Timezone</th>
              <th>Handling days</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data?.map((l) => (
              <tr key={l.id} className={l.is_active ? '' : 'dim'}>
                <td>
                  <Link to={`/locations/${l.id}`}>{l.code}</Link>
                </td>
                <td>{l.name}</td>
                <td>{l.timezone ?? <span className="muted">default</span>}</td>
                <td>{l.handling_days}</td>
                <td>{l.is_active ? <Badge tone="good">active</Badge> : <Badge tone="muted">inactive</Badge>}</td>
                <td>
                  <button className="btn btn-small" onClick={() => setDialog({ loc: l })}>
                    Edit
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </DataState>
      {dialog && <LocationDialog loc={dialog.loc} onClose={() => setDialog(null)} />}
    </div>
  )
}

function LocationDialog({ loc, onClose }: { loc?: Location; onClose: () => void }) {
  const [create] = useCreateLocationMutation()
  const [update] = useUpdateLocationMutation()
  const [code, setCode] = useState(loc?.code ?? '')
  const [name, setName] = useState(loc?.name ?? '')
  const [tz, setTz] = useState(loc?.timezone ?? '')
  const [handling, setHandling] = useState(String(loc?.handling_days ?? 0))
  const [active, setActive] = useState(loc?.is_active ?? true)
  const h = Number(handling)
  const body = { code: code.trim(), name: name.trim(), timezone: tz.trim() || null, handling_days: h, is_active: active }
  const idemKey = useIdempotencyKey(body)
  return (
    <ActionDialog
      title={loc ? `Edit ${loc.code}` : 'New location'}
      onClose={onClose}
      inputsKey=""
      canSubmit={!!code.trim() && !!name.trim() && Number.isInteger(h) && h >= 0}
      applyLabel={loc ? 'Save' : 'Create'}
      successMessage={loc ? 'Location updated; orders re-planned.' : 'Location created.'}
      apply={() =>
        loc
          ? update({ id: loc.id, body: { expected_version: loc.version, name: body.name, timezone: body.timezone, handling_days: h, is_active: active } }).unwrap()
          : create({ idempotencyKey: idemKey, body }).unwrap()
      }
    >
      <Field label="Code">
        <input value={code} onChange={(e) => setCode(e.target.value)} disabled={!!loc} maxLength={32} autoFocus={!loc} />
      </Field>
      <Field label="Name">
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={128} />
      </Field>
      <Field label="Timezone" hint="IANA name, e.g. America/Chicago. Decides what 'today' means for promises here.">
        <input value={tz} onChange={(e) => setTz(e.target.value)} placeholder="America/New_York" />
      </Field>
      <Field label="Handling days" hint="Added to every promise from this location (pick/pack time).">
        <input type="number" min={0} step={1} value={handling} onChange={(e) => setHandling(e.target.value)} />
      </Field>
      <label className="check">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active (new allocations can use it)
      </label>
    </ActionDialog>
  )
}

const OPEN_RECEIPTS = ['PLANNED', 'IN_TRANSIT'] as const

export function LocationDetailPage() {
  const id = Number(useParams().id)
  const loc = useLocationQuery(id)
  const balances = useBalancesQuery({ location_id: id })
  const receipts = useReceiptsQuery({ location_id: id, status: [...OPEN_RECEIPTS], limit: 50 })
  const orders = useOrdersQuery({ location_id: id, status: ['CONFIRMED', 'FULFILLING'], sort: 'promised_date', limit: 20 })
  const { skuCode } = useLookups()
  const [editing, setEditing] = useState(false)
  return (
    <div className="page">
      <p className="crumbs">
        <Link to="/locations">← Locations</Link>
      </p>
      <DataState isLoading={loc.isLoading} error={loc.error} onRetry={loc.refetch}>
        {loc.data && (
          <>
            <header className="page-head">
              <h1>
                {loc.data.code} <span className="muted">{loc.data.name}</span>{' '}
                {loc.data.is_active ? <Badge tone="good">active</Badge> : <Badge tone="muted">inactive</Badge>}
              </h1>
              <button className="btn" onClick={() => setEditing(true)}>
                Edit
              </button>
            </header>
            <p className="muted">
              Timezone {loc.data.timezone ?? 'default (UTC)'} · {loc.data.handling_days} handling{' '}
              {loc.data.handling_days === 1 ? 'day' : 'days'} added to every promise from here
            </p>
            <div className="grid-2">
              <section className="card">
                <h2>On hand</h2>
                <DataState isLoading={balances.isLoading} error={balances.error} onRetry={balances.refetch} isEmpty={balances.data?.length === 0} empty="No stock here.">
                  <table className="table compact" aria-label="On hand by SKU">
                    <thead>
                      <tr>
                        <th>SKU</th>
                        <th>On hand</th>
                        <th>Reserved</th>
                        <th>Free</th>
                      </tr>
                    </thead>
                    <tbody>
                      {balances.data?.map((b) => (
                        <tr key={b.sku_id}>
                          <td>
                            <Link to={`/skus/${b.sku_id}`}>{skuCode(b.sku_id)}</Link>
                          </td>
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
                <DataState isLoading={receipts.isLoading} error={receipts.error} onRetry={receipts.refetch} isEmpty={receipts.data?.items.length === 0} empty="Nothing inbound.">
                  <table className="table compact" aria-label="Inbound receipts">
                    <thead>
                      <tr>
                        <th>Receipt</th>
                        <th>SKU</th>
                        <th>Qty</th>
                        <th>Arrives</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {receipts.data?.items.map((r) => (
                        <tr key={r.id}>
                          <td>{r.receipt_number}</td>
                          <td>{skuCode(r.sku_id)}</td>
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
              <header className="page-head">
                <h2>Open orders planned here</h2>
                <Link className="btn btn-small" to={`/orders?sort=promised_date&location_id=${id}`}>
                  All orders here
                </Link>
              </header>
              <DataState isLoading={orders.isLoading} error={orders.error} onRetry={orders.refetch} isEmpty={orders.data?.items.length === 0} empty="No open orders are planned to ship from here.">
                <table className="table compact" aria-label="Open orders planned here">
                  <thead>
                    <tr>
                      <th>Order</th>
                      <th>Customer</th>
                      <th>Priority</th>
                      <th>Promised</th>
                      <th>Status</th>
                      <th>Exceptions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {orders.data?.items.map((o) => (
                      <tr key={o.id}>
                        <td>
                          <Link to={`/orders/${o.id}`}>{o.order_number}</Link>
                        </td>
                        <td>{o.customer_name}</td>
                        <td>
                          <PriorityBadge priority={o.priority} />
                        </td>
                        <td>{o.promised_date ? fmtDate(o.promised_date) : <span className="muted">cannot promise</span>}</td>
                        <td>
                          <StatusBadge status={o.status} />
                        </td>
                        <td>
                          {o.exception_types.map((t) => (
                            <ExceptionChip key={t} type={t} />
                          ))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {orders.data && orders.data.total > orders.data.items.length && (
                  <p className="muted small">
                    Showing {orders.data.items.length} of {orders.data.total}, earliest promise first.
                  </p>
                )}
              </DataState>
            </section>
            {editing && <LocationDialog loc={loc.data} onClose={() => setEditing(false)} />}
          </>
        )}
      </DataState>
    </div>
  )
}
