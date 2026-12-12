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
import { ActiveText, Badge, Breadcrumbs, KpiStrip, PageHeader, PriorityBadge, StatusBadge, TablePanel, type Kpi } from '../components/ui'
import { useOpenReceipts } from '../lib/liveData'
import { IconPlus } from '../components/icons'
import { ExceptionSummary, PromiseCell } from './OrdersPage'
import { useIdempotencyKey } from '../lib/hooks'
import { useLookups } from '../lib/lookups'

export function LocationsPage() {
  const { data, isLoading, error, refetch } = useLocationsQuery()
  const [dialog, setDialog] = useState<{ loc?: Location } | null>(null)
  const kpis = useLocationKpis(data)
  return (
    <div className="page">
      <PageHeader
        title="Locations"
        description="Sites that hold stock and ship orders. Each location's timezone decides what 'today' means, and its handling days are added to every promise from there."
        actions={
          <button className="btn btn-primary" onClick={() => setDialog({})}>
            <IconPlus /> New location
          </button>
        }
      />
      <KpiStrip label="Location summary" items={kpis} />
      <TablePanel label="Locations" title="All locations" count={data ? `${data.length} ${data.length === 1 ? 'location' : 'locations'}` : undefined}>
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.length === 0} empty="No locations yet. Add one to start planning stock." rows={4}>
        <div className="table-wrap">
          <table className="table" aria-label="Locations">
            <thead>
              <tr>
                <th>Code</th>
                <th>Name</th>
                <th>Timezone</th>
                <th className="num">Handling days</th>
                <th>Status</th>
                <th>
                  <span className="sr-only">Row actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data?.map((l) => (
                <tr key={l.id} className={l.is_active ? '' : 'dim'}>
                  <td>
                    <Link className="order-link" to={`/locations/${l.id}`}>
                      {l.code}
                    </Link>
                  </td>
                  <td>{l.name}</td>
                  <td>{l.timezone ?? <span className="muted">default (UTC)</span>}</td>
                  <td className="num">{l.handling_days}</td>
                  <td>
                    <ActiveText on={l.is_active} />
                  </td>
                  <td>
                    <div className="row-actions">
                      <button className="btn btn-sm btn-ghost" onClick={() => setDialog({ loc: l })}>
                        Edit
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </DataState>
      </TablePanel>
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
  const { skuCode, arrivalText } = useLookups()
  const [editing, setEditing] = useState(false)
  return (
    <div className="page">
      <Breadcrumbs items={[{ label: 'Locations', to: '/locations' }, { label: loc.data?.code ?? '…' }]} />
      <DataState isLoading={loc.isLoading} error={loc.error} onRetry={loc.refetch} rows={4}>
        {loc.data && (
          <>
            <header className="page-header">
              <div className="page-header-row">
                <div className="page-header-text">
                  <div className="order-title">
                    <h1>
                      {loc.data.code} <span className="muted">{loc.data.name}</span>
                    </h1>
                    <ActiveText on={loc.data.is_active} />
                  </div>
                  <p className="page-desc">
                    Timezone {loc.data.timezone ?? 'default (UTC)'} · {loc.data.handling_days} handling{' '}
                    {loc.data.handling_days === 1 ? 'day' : 'days'} added to every promise from here
                  </p>
                </div>
                <div className="page-actions">
                  <button className="btn" onClick={() => setEditing(true)}>
                    Edit location
                  </button>
                </div>
              </div>
            </header>
            <KpiStrip
              compact
              label="Location figures"
              items={[
                { label: 'SKUs stocked', value: balances.data?.filter((b) => b.on_hand > 0).length },
                {
                  label: 'Units on hand',
                  value: balances.data?.reduce((n, b) => n + b.on_hand, 0).toLocaleString(),
                  tone: 'good',
                  sub: balances.data ? `${balances.data.reduce((n, b) => n + b.free_on_hand, 0).toLocaleString()} free to promise` : undefined,
                },
                {
                  label: 'Inbound open',
                  value: receipts.data?.total,
                  sub:
                    receipts.data && receipts.data.total <= receipts.data.items.length
                      ? `${receipts.data.items.reduce((n, r) => n + r.quantity, 0).toLocaleString()} units`
                      : undefined,
                },
                { label: 'Open orders planned here', value: orders.data?.total, to: `/orders?sort=promised_date&location_id=${id}` },
              ]}
            />
            <div className="grid-2">
              <TablePanel title="On hand" count={balances.data ? `${balances.data.length} ${balances.data.length === 1 ? 'SKU' : 'SKUs'}` : undefined}>
                <DataState isLoading={balances.isLoading} error={balances.error} onRetry={balances.refetch} isEmpty={balances.data?.length === 0} empty="No stock here." rows={3}>
                  <div className="table-wrap">
                    <table className="table table-compact" aria-label="On hand by SKU">
                      <thead>
                        <tr>
                          <th>SKU</th>
                          <th className="num">On hand</th>
                          <th className="num">Reserved</th>
                          <th className="num">Free</th>
                        </tr>
                      </thead>
                      <tbody>
                        {balances.data?.map((b) => (
                          <tr key={b.sku_id}>
                            <td>
                              <Link className="order-link" to={`/skus/${b.sku_id}`}>
                                {skuCode(b.sku_id)}
                              </Link>
                            </td>
                            <td className="num">{b.on_hand}</td>
                            <td className="num">{b.hard_reserved}</td>
                            <td className="num strong">{b.free_on_hand}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </DataState>
              </TablePanel>
              <TablePanel title="Inbound" count={receipts.data ? `${receipts.data.total} open` : undefined}>
                <DataState isLoading={receipts.isLoading} error={receipts.error} onRetry={receipts.refetch} isEmpty={receipts.data?.items.length === 0} empty="Nothing inbound." rows={3}>
                  <div className="table-wrap">
                    <table className="table table-compact" aria-label="Inbound receipts">
                      <thead>
                        <tr>
                          <th>Receipt</th>
                          <th>SKU</th>
                          <th className="num">Qty</th>
                          <th>Arrives</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {receipts.data?.items.map((r) => (
                          <tr key={r.id}>
                            <td className="mono">{r.receipt_number}</td>
                            <td className="mono">{skuCode(r.sku_id)}</td>
                            <td className="num">{r.quantity}</td>
                            <td className="nowrap">
                              {arrivalText(r.expected_arrival_time, r.location_id)} {r.is_delayed && <Badge tone="warn">delayed</Badge>}
                            </td>
                            <td>
                              <StatusBadge status={r.status} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </DataState>
              </TablePanel>
            </div>
            <TablePanel
              title="Open orders planned here"
              count={orders.data ? `${orders.data.total} ${orders.data.total === 1 ? 'order' : 'orders'}` : undefined}
              tools={
                <Link className="btn btn-sm" to={`/orders?sort=promised_date&location_id=${id}`}>
                  All orders here
                </Link>
              }
            >
              <DataState isLoading={orders.isLoading} error={orders.error} onRetry={orders.refetch} isEmpty={orders.data?.items.length === 0} empty="No open orders are planned to ship from here." rows={4}>
                <div className="table-wrap">
                  <table className="table table-compact" aria-label="Open orders planned here">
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
                            <Link className="order-link" to={`/orders/${o.id}`}>
                              {o.order_number}
                            </Link>
                          </td>
                          <td>{o.customer_name}</td>
                          <td>
                            <PriorityBadge priority={o.priority} />
                          </td>
                          <td className={`nowrap ${o.requested_ship_date && o.promised_date && o.promised_date > o.requested_ship_date ? 'text-bad' : ''}`}>
                            <PromiseCell o={o} />
                          </td>
                          <td>
                            <StatusBadge status={o.status} />
                          </td>
                          <td>
                            <ExceptionSummary types={o.exception_types} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {orders.data && orders.data.total > orders.data.items.length && (
                  <p className="panel-note panel-note-foot">
                    Showing {orders.data.items.length} of {orders.data.total}, earliest promise first.
                  </p>
                )}
              </DataState>
            </TablePanel>
            {editing && <LocationDialog loc={loc.data} onClose={() => setEditing(false)} />}
          </>
        )}
      </DataState>
    </div>
  )
}

/** Site-level figures from the location list, stock balances and the open inbound book. */
function useLocationKpis(locations: Location[] | undefined): Kpi[] {
  const balances = useBalancesQuery()
  const inbound = useOpenReceipts()
  const active = locations?.filter((l) => l.is_active)
  const zones = active ? new Set(active.map((l) => l.timezone ?? 'default')).size : undefined
  const units = balances.data?.reduce((n, b) => n + b.on_hand, 0)
  const free = balances.data?.reduce((n, b) => n + b.free_on_hand, 0)
  return [
    { label: 'Active sites', value: active?.length, sub: zones != null ? `${zones} ${zones === 1 ? 'time zone' : 'time zones'}` : undefined },
    { label: 'Units on hand', value: units?.toLocaleString(), tone: 'good', sub: free != null ? `${free.toLocaleString()} free to promise` : undefined },
    {
      label: 'Inbound open',
      value: inbound.data?.total,
      sub: inbound.stats.complete ? `${inbound.stats.units.toLocaleString()} units` : undefined,
      to: '/supply',
    },
    { label: 'Inactive sites', value: locations ? locations.length - (active?.length ?? 0) : undefined, tone: 'muted', sub: 'not used for new plans' },
  ]
}
