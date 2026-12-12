import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useAtpQuery, useBalancesQuery, useCreateSkuMutation, useReceiptsQuery, useSkuQuery, useSkusQuery, useUpdateSkuMutation } from '../api/api'
import type { AtpPoint, Sku } from '../api/types'
import { ActionDialog, Field } from '../components/ActionDialog'
import { DataState } from '../components/DataState'
import { ActiveText, Badge, Breadcrumbs, KpiStrip, PageHeader, SearchIcon, Segmented, StatusBadge, TablePanel, type Kpi } from '../components/ui'
import { IconPlus } from '../components/icons'
import { useIdempotencyKey } from '../lib/hooks'
import { useLookups } from '../lib/lookups'
import { AtpTable } from './OrderDetailPage'

export function SkusPage() {
  const [q, setQ] = useState('')
  const [showInactive, setShowInactive] = useState(false)
  const { data, isLoading, error, refetch } = useSkusQuery({ q: q || undefined, include_inactive: showInactive })
  const [dialog, setDialog] = useState<{ sku?: Sku } | null>(null)
  const all = useSkusQuery({ include_inactive: true }).data
  const active = all?.filter((s) => s.is_active)
  const withLead = active?.filter((s) => s.lead_time_days != null)
  const kpis: Kpi[] = [
    { label: 'Active SKUs', value: active?.length, sub: all ? `of ${all.length} in the catalog` : undefined },
    { label: 'With lead time', value: withLead?.length, tone: 'good', sub: 'can be estimated past supply' },
    { label: 'No lead time', value: active && withLead ? active.length - withLead.length : undefined, tone: 'warn', sub: 'only promisable from supply' },
    { label: 'Inactive', value: all && active ? all.length - active.length : undefined, tone: 'muted', sub: 'closed to new lines' },
  ]
  return (
    <div className="page">
      <PageHeader
        title="SKUs"
        description="Items you promise against. Lead time is used to estimate a date when no stock or inbound covers an order; open a SKU for its available-to-promise by location."
        actions={
          <button className="btn btn-primary" onClick={() => setDialog({})}>
            <IconPlus /> New SKU
          </button>
        }
      />
      <KpiStrip label="SKU summary" items={kpis} />
      <TablePanel
        label="SKUs"
        title={showInactive ? 'All SKUs' : 'Active SKUs'}
        count={data ? `${data.length} ${data.length === 1 ? 'SKU' : 'SKUs'}` : undefined}
        tools={
          <>
            <label className="search">
              <SearchIcon />
              <input type="search" placeholder="Search code or name" aria-label="Search SKUs" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
            <label className="check">
              <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} /> Show inactive
            </label>
          </>
        }
      >
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.length === 0} empty={q ? 'No SKUs match this search.' : 'No SKUs found.'}>
        <div className="table-wrap">
          <table className="table" aria-label="SKUs">
            <thead>
              <tr>
                <th>Code</th>
                <th>Name</th>
                <th>UoM</th>
                <th className="num">Lead time</th>
                <th>Status</th>
                <th>
                  <span className="sr-only">Row actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data?.map((s) => (
                <tr key={s.id} className={s.is_active ? '' : 'dim'}>
                  <td>
                    <Link className="order-link" to={`/skus/${s.id}`}>
                      {s.sku_code}
                    </Link>
                  </td>
                  <td>{s.name}</td>
                  <td className="muted">{s.uom ?? ''}</td>
                  <td className="num">{s.lead_time_days == null ? <span className="muted">none</span> : `${s.lead_time_days} days`}</td>
                  <td>{s.is_active ? <ActiveText on /> : <ActiveText on={false} />}</td>
                  <td>
                    <div className="row-actions">
                      <button className="btn btn-sm btn-ghost" onClick={() => setDialog({ sku: s })}>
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
  const { locCode, arrivalText } = useLookups()
  return (
    <div className="page">
      <Breadcrumbs items={[{ label: 'SKUs', to: '/skus' }, { label: sku.data?.sku_code ?? '…' }]} />
      <DataState isLoading={sku.isLoading} error={sku.error} onRetry={sku.refetch} rows={4}>
        {sku.data && (
          <>
            <header className="page-header">
              <div className="page-header-row">
                <div className="page-header-text">
                  <h1>
                    <span className="mono">{sku.data.sku_code}</span> <span className="muted">{sku.data.name}</span>
                  </h1>
                  <p className="page-desc">
                    {sku.data.lead_time_days == null ? 'No supplier lead time: uncovered demand cannot be promised.' : `Supplier lead time ${sku.data.lead_time_days} days.`}
                    {!sku.data.is_active && ' Inactive: not available for new lines.'}
                  </p>
                </div>
                <div className="page-actions">
                  <Link className="btn" to={`/orders?sort=promised_date&sku_id=${id}`}>
                    Orders for this SKU
                  </Link>
                </div>
              </div>
            </header>
            <KpiStrip
              compact
              label="SKU figures"
              items={[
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
                { label: 'Stocked at', value: balances.data?.filter((b) => b.on_hand > 0).length, sub: 'locations with stock' },
                {
                  label: 'Lead time',
                  value: sku.data.lead_time_days == null ? 'None' : `${sku.data.lead_time_days}d`,
                  tone: sku.data.lead_time_days == null ? 'warn' : 'total',
                  sub: sku.data.lead_time_days == null ? 'cannot estimate past supply' : 'supplier lead time',
                },
              ]}
            />
            <div className="grid-2">
              <TablePanel title="On hand" count={balances.data ? `${balances.data.length} ${balances.data.length === 1 ? 'location' : 'locations'}` : undefined}>
                <DataState isLoading={balances.isLoading} error={balances.error} isEmpty={balances.data?.length === 0} empty="No stock anywhere." rows={3}>
                  <div className="table-wrap">
                    <table className="table table-compact" aria-label="On hand by location">
                      <thead>
                        <tr>
                          <th>Location</th>
                          <th className="num">On hand</th>
                          <th className="num">Reserved</th>
                          <th className="num">Free</th>
                        </tr>
                      </thead>
                      <tbody>
                        {balances.data?.map((b) => (
                          <tr key={b.location_id}>
                            <td>
                              <Link to={`/locations/${b.location_id}`}>{locCode(b.location_id)}</Link>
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
                <DataState isLoading={receipts.isLoading} error={receipts.error} isEmpty={receipts.data?.items.length === 0} empty="Nothing inbound." rows={3}>
                  <div className="table-wrap">
                    <table className="table table-compact" aria-label="Inbound receipts">
                      <thead>
                        <tr>
                          <th>Receipt</th>
                          <th>Location</th>
                          <th className="num">Qty</th>
                          <th>Arrives</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {receipts.data?.items.map((r) => (
                          <tr key={r.id}>
                            <td className="mono">{r.receipt_number}</td>
                            <td>{locCode(r.location_id)}</td>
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
            <AtpPanel atp={atp} />
          </>
        )}
      </DataState>
    </div>
  )
}

/** One panel, one location at a time; locations with no supply or demand are listed, not drawn as empty tables. */
function AtpPanel({ atp }: { atp: ReturnType<typeof useAtpQuery> }) {
  const { locCode } = useLookups()
  const locs: Record<string, AtpPoint[]> = atp.data?.locations ?? {}
  const entries = Object.entries(locs)
  const withData = entries.filter(([, pts]) => pts.length > 0)
  const empty = entries.filter(([, pts]) => pts.length === 0)
  const [picked, setPicked] = useState<string | null>(null)
  const current = picked && withData.some(([l]) => l === picked) ? picked : withData[0]?.[0]
  const points = withData.find(([l]) => l === current)?.[1] ?? []
  return (
    <TablePanel
      title="Available to promise"
      count={atp.data ? `${withData.length} ${withData.length === 1 ? 'location' : 'locations'}` : undefined}
      tools={
        withData.length > 1 ? (
          <Segmented
            label="Location"
            options={withData.map(([l]) => ({ value: l, label: locCode(Number(l)) }))}
            value={current ?? ''}
            onChange={setPicked}
          />
        ) : undefined
      }
    >
      <p className="panel-note">
        How many more units could be promised from each date, after every confirmed order. A new order for more than the ATP on a date
        cannot ship by that date.
      </p>
      <DataState
        isLoading={atp.isLoading}
        error={atp.error}
        onRetry={atp.refetch}
        isEmpty={atp.data && withData.length === 0}
        empty="No supply or demand at any location."
        rows={3}
      >
        {current && <AtpTable points={points} caption={`ATP at ${locCode(Number(current))}`} />}
        {empty.length > 0 && (
          <p className="panel-note muted small">No supply or demand at {empty.map(([l]) => locCode(Number(l))).join(', ')}.</p>
        )}
      </DataState>
    </TablePanel>
  )
}
