import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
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
import { IconChevronLeft, IconChevronRight, IconPlus, IconSliders, IconX } from '../components/icons'
import { Pagination } from '../components/Pagination'
import { Badge, KpiStrip, Menu, PageHeader, SearchIcon, StatusBadge, TablePanel, type Kpi } from '../components/ui'
import { fmtDate, fmtDateTime, isoToLocalInput, localInputToIso, plural, todayIso } from '../lib/format'
import { useIdempotencyKey } from '../lib/hooks'
import { useOpenReceipts } from '../lib/liveData'
import { useLookups } from '../lib/lookups'

type Dialog =
  | { kind: 'new' }
  | { kind: 'edit' | 'expedite' | 'cancel' | 'receive'; r: Receipt }
  | { kind: 'adjust'; b?: Balance }

const ACTIVE: ReceiptStatus[] = ['PLANNED', 'IN_TRANSIT']
const LIMIT = 25

const isOpen = (r: Receipt) => r.status === 'PLANNED' || r.status === 'IN_TRANSIT'
/** Overdue = open and its arrival day is before today at its location (as the planner flags RECEIPT_OVERDUE). */
function useReceiptDays() {
  const { arrivalDay, locToday, arrivalText } = useLookups()
  return { arrivalDay, arrivalText, isOverdue: (r: Receipt) => isOpen(r) && arrivalDay(r) < locToday(r.location_id) }
}

export function SupplyPage() {
  const { skus, locations, locCode, skuCode } = useLookups()
  const { arrivalDay, arrivalText, isOverdue } = useReceiptDays()
  const [sp, setSp] = useSearchParams()
  const overdueOnly = sp.get('view') === 'overdue'
  const [day, setDay] = useState<string | null>(null)
  const [statusSet, setStatusSet] = useState<'active' | 'all'>('active')
  const [skuId, setSkuId] = useState('')
  const [locId, setLocId] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [dialog, setDialog] = useState<Dialog | null>(null)

  const filters = { sku_id: skuId ? Number(skuId) : undefined, location_id: locId ? Number(locId) : undefined }
  const receipts = useReceiptsQuery({ ...filters, status: statusSet === 'active' ? ACTIVE : [], q: q || undefined, limit: LIMIT, offset })
  const balances = useBalancesQuery(filters)
  const open = useOpenReceipts()
  // Day / overdue views are cut from the full open book (one page holds all of it), then narrowed by the toolbar filters.
  const focused = day != null || overdueOnly
  const focusedRows = useMemo(() => {
    if (!focused) return []
    const needle = q.trim().toLowerCase()
    return (open.data?.items ?? [])
      .filter((r) => (day ? arrivalDay(r) === day : isOverdue(r)))
      .filter((r) => (!filters.sku_id || r.sku_id === filters.sku_id) && (!filters.location_id || r.location_id === filters.location_id))
      .filter((r) => !needle || r.receipt_number.toLowerCase().includes(needle))
      .sort((a, b) => a.expected_arrival_time.localeCompare(b.expected_arrival_time))
  }, [focused, day, open.data, q, skuId, locId, arrivalDay, isOverdue])
  const rows = focused ? focusedRows : receipts.data?.items
  const clearFocus = () => {
    setDay(null)
    if (overdueOnly) {
      const next = new URLSearchParams(sp)
      next.delete('view')
      setSp(next, { replace: true })
    }
  }
  const pickDay = (d: string | null) => {
    setDay(d)
    if (overdueOnly) {
      const next = new URLSearchParams(sp)
      next.delete('view')
      setSp(next, { replace: true })
    }
  }

  const s = open.stats
  const known = <T,>(v: T) => (s.complete ? v : undefined)
  const kpis: Kpi[] = [
    { label: 'Inbound open', value: s.total, sub: s.complete ? `${s.units.toLocaleString()} units inbound` : undefined },
    { label: 'In transit', value: known(s.inTransit), sub: s.complete && s.total != null ? `of ${s.total} open receipts` : undefined },
    { label: 'Arriving next 7 days', value: known(s.thisWeek), tone: 'good', sub: s.complete ? `${plural(s.waitingLines, 'order line')} waiting` : undefined },
    { label: 'Delayed', value: known(s.delayed), tone: 'warn', sub: 'ETA moved later than planned' },
    { label: 'Overdue', value: known(s.overdue), tone: 'bad', sub: 'past ETA, not received', to: '/supply?view=overdue' },
  ]

  return (
    <div className="page">
      <PageHeader
        title="Supply"
        description="Inbound receipts and stock on hand that promises are built from. Changing a receipt re-plans every order that depends on it; preview first."
        actions={
          <>
            <button className="btn" onClick={() => setDialog({ kind: 'adjust' })}>
              <IconSliders /> Adjust stock
            </button>
            <button className="btn btn-primary" onClick={() => setDialog({ kind: 'new' })}>
              <IconPlus /> New receipt
            </button>
          </>
        }
      />

      <KpiStrip label="Supply summary" items={kpis} />

      <div className="with-aside wide-aside">
        <div className="stack">
          <TablePanel
            label="Inbound receipts"
            title={
              focused ? (
                <>
                  {day ? `Arriving ${fmtDate(day)}` : 'Overdue receipts'}
                  <button className="chip on chip-clear" onClick={clearFocus} aria-label={day ? 'Show all receipts' : 'Clear overdue filter'}>
                    {day ? 'Day' : 'Overdue'} <IconX size={12} />
                  </button>
                </>
              ) : (
                'Inbound receipts'
              )
            }
            count={focused ? (open.data ? plural(focusedRows.length, 'receipt') : undefined) : receipts.data ? plural(receipts.data.total, 'receipt') : undefined}
            tools={
              <>
                <label className="search">
                  <SearchIcon />
                  <input type="search" placeholder="Receipt #" aria-label="Search receipts" value={q} onChange={(e) => (setQ(e.target.value), setOffset(0))} />
                </label>
                <label className="field">
                  <span className="sr-only">SKU</span>
                  <select value={skuId} onChange={(e) => (setSkuId(e.target.value), setOffset(0))} aria-label="SKU">
                    <option value="">All SKUs</option>
                    {skus.map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.sku_code}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span className="sr-only">Location</span>
                  <select value={locId} onChange={(e) => (setLocId(e.target.value), setOffset(0))} aria-label="Location">
                    <option value="">All locations</option>
                    {locations.map((l) => (
                      <option key={l.id} value={l.id}>
                        {l.code}
                      </option>
                    ))}
                  </select>
                </label>
                {!focused && (
                  <span className="toggle-group" role="group" aria-label="Receipt status">
                    {(['active', 'all'] as const).map((v) => (
                      <button key={v} type="button" className={`toggle ${statusSet === v ? 'on' : ''}`} aria-pressed={statusSet === v} onClick={() => (setStatusSet(v), setOffset(0))}>
                        {v === 'active' ? 'Open' : 'All'}
                      </button>
                    ))}
                  </span>
                )}
                {(skuId || locId || q) && (
                  <button className="btn btn-ghost btn-sm" onClick={() => (setSkuId(''), setLocId(''), setQ(''), setOffset(0))}>
                    Clear filters
                  </button>
                )}
              </>
            }
          >
            <DataState
              isLoading={focused ? open.isLoading : receipts.isLoading}
              error={focused ? open.error : receipts.error}
              onRetry={focused ? open.refetch : receipts.refetch}
              isEmpty={rows?.length === 0}
              empty={
                day
                  ? `No open receipts arrive on ${fmtDate(day)}${skuId || locId || q ? ' with these filters' : ''}.`
                  : overdueOnly
                    ? 'Nothing overdue. Every open receipt is still before its expected arrival.'
                    : q || skuId || locId
                      ? 'No receipts match these filters.'
                      : 'Nothing inbound. Create a receipt when a PO is placed.'
              }
            >
              <div className={`table-wrap ${!focused && receipts.isFetching ? 'refreshing' : ''}`}>
                <table className="table" aria-label="Receipts">
                  <thead>
                    <tr>
                      <th>Receipt</th>
                      <th>SKU</th>
                      <th>Location</th>
                      <th className="num">Qty</th>
                      <th>Status</th>
                      <th>Arrives</th>
                      <th className="num" title="Open order lines planned against this receipt">
                        Waiting
                      </th>
                      <th>
                        <span className="sr-only">Row actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows?.map((r) => {
                      const o = isOpen(r)
                      const overdue = isOverdue(r)
                      return (
                        <tr key={r.id} className={`${o ? '' : 'dim'} ${day && arrivalDay(r) === day ? 'row-selected' : ''}`}>
                          <td className="mono strong">{r.receipt_number}</td>
                          <td className="mono">{skuCode(r.sku_id)}</td>
                          <td>{locCode(r.location_id)}</td>
                          <td className="num">
                            {r.status === 'RECEIVED' && r.received_qty != null && r.received_qty !== r.quantity ? (
                              <>
                                {r.received_qty} <span className="muted">of {r.quantity}</span>
                              </>
                            ) : (
                              r.quantity
                            )}
                          </td>
                          <td>
                            <StatusBadge status={r.status} />
                          </td>
                          <td className="nowrap">
                            <span className={overdue ? 'text-bad strong' : ''}>{fmtDate(arrivalDay(r))}</span>
                            {overdue && (
                              <>
                                {' '}
                                <Badge tone="bad">overdue</Badge>
                              </>
                            )}
                            {r.is_delayed && o && r.original_expected_arrival !== r.expected_arrival_time && (
                              <>
                                {' '}
                                <Badge tone="warn">delayed</Badge>
                                <span className="sub">was {arrivalText(r.original_expected_arrival, r.location_id)}</span>
                              </>
                            )}
                            {r.status === 'CANCELED' && r.cancel_reason && <span className="sub">Canceled: {r.cancel_reason}</span>}
                          </td>
                          <td className="num">{r.dependent_lines || <span className="muted">—</span>}</td>
                          <td>
                            <div className="row-actions">
                              {o && (
                                <Menu label="Actions">
                                  <button onClick={() => setDialog({ kind: 'receive', r })}>Receive…</button>
                                  <button onClick={() => setDialog({ kind: 'expedite', r })}>Expedite…</button>
                                  <button onClick={() => setDialog({ kind: 'edit', r })}>Edit date / qty / status…</button>
                                  <hr />
                                  <button className="danger" onClick={() => setDialog({ kind: 'cancel', r })}>
                                    Cancel receipt…
                                  </button>
                                </Menu>
                              )}
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              {!focused && receipts.data && (
                <div className="panel-foot">
                  <Pagination total={receipts.data.total} limit={LIMIT} offset={offset} noun="receipt" onChange={setOffset} />
                </div>
              )}
            </DataState>
          </TablePanel>

          <TablePanel label="Inventory on hand" title="Inventory on hand" count={balances.data ? plural(balances.data.length, 'balance') : undefined}>
            <DataState
              isLoading={balances.isLoading}
              error={balances.error}
              onRetry={balances.refetch}
              isEmpty={balances.data?.length === 0}
              empty="No stock recorded. Receive a receipt or adjust stock to add some."
              rows={4}
            >
              <div className="table-wrap">
                <table className="table table-compact" aria-label="On-hand balances">
                  <thead>
                    <tr>
                      <th>SKU</th>
                      <th>Location</th>
                      <th className="num">On hand</th>
                      <th className="num" title="Released to shipments, not yet shipped">
                        Reserved
                      </th>
                      <th className="num" title="On hand minus reserved: what the engine can allocate">
                        Free
                      </th>
                      <th>
                        <span className="sr-only">Row actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {balances.data?.map((b) => (
                      <tr key={`${b.sku_id}-${b.location_id}`}>
                        <td className="mono">{skuCode(b.sku_id)}</td>
                        <td>{locCode(b.location_id)}</td>
                        <td className="num">{b.on_hand}</td>
                        <td className="num">{b.hard_reserved || <span className="muted">0</span>}</td>
                        <td className="num strong">{b.free_on_hand}</td>
                        <td>
                          <div className="row-actions">
                            <button className="btn btn-sm btn-ghost" onClick={() => setDialog({ kind: 'adjust', b })}>
                              Adjust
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
        </div>

        <aside className="aside" aria-label="Arrivals">
          <ArrivalsCalendar receipts={open.data?.items} complete={s.complete} selected={day} onSelect={pickDay} />
        </aside>
      </div>

      {dialog?.kind === 'new' && <NewReceiptDialog onClose={() => setDialog(null)} />}
      {dialog?.kind === 'edit' && <EditReceiptDialog r={dialog.r} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'expedite' && <ExpediteDialog r={dialog.r} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'cancel' && <CancelReceiptDialog r={dialog.r} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'receive' && <ReceiveDialog r={dialog.r} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'adjust' && <AdjustDialog b={dialog.b} onClose={() => setDialog(null)} />}
    </div>
  )
}

const DOW = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa']
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

/** Month view of open receipts by expected arrival day. Clicking a day filters the receipts table to it. */
function ArrivalsCalendar({
  receipts,
  complete,
  selected,
  onSelect,
}: {
  receipts: Receipt[] | undefined
  complete: boolean
  selected: string | null
  onSelect: (day: string | null) => void
}) {
  const { skuCode, locCode } = useLookups()
  const { arrivalDay, isOverdue } = useReceiptDays()
  const today = todayIso()
  const [month, setMonth] = useState(() => {
    const d = new Date()
    return { y: d.getFullYear(), m: d.getMonth() }
  })
  const byDay = useMemo(() => {
    const m = new Map<string, Receipt[]>()
    for (const r of receipts ?? []) {
      const k = arrivalDay(r)
      m.set(k, [...(m.get(k) ?? []), r])
    }
    return m
  }, [receipts, arrivalDay])

  const first = new Date(month.y, month.m, 1)
  const daysInMonth = new Date(month.y, month.m + 1, 0).getDate()
  const cells: (string | null)[] = [...Array(first.getDay()).fill(null)]
  for (let d = 1; d <= daysInMonth; d++) cells.push(todayIso(new Date(month.y, month.m, d)))
  const shift = (n: number) => setMonth(({ y, m }) => ({ y: m + n < 0 ? y - 1 : m + n > 11 ? y + 1 : y, m: (m + n + 12) % 12 }))

  // Without a selection, show what lands next (including anything already overdue).
  const list = selected
    ? (byDay.get(selected) ?? [])
    : [...(receipts ?? [])].sort((a, b) => a.expected_arrival_time.localeCompare(b.expected_arrival_time)).slice(0, 5)
  return (
    <section className="aside-panel">
      <div className="cal-head">
        <h2>
          Arrivals <span className="muted">· {MONTH_NAMES[month.m]} {month.y}</span>
        </h2>
        <span className="cal-nav">
          <button className="icon-btn" onClick={() => shift(-1)} aria-label="Previous month">
            <IconChevronLeft />
          </button>
          <button className="icon-btn" onClick={() => shift(1)} aria-label="Next month">
            <IconChevronRight />
          </button>
        </span>
      </div>
      <div className="cal-grid" role="group" aria-label={`Open receipt arrivals, ${MONTH_NAMES[month.m]} ${month.y}`}>
        {DOW.map((d) => (
          <div key={d} className="cal-dow" aria-hidden="true">
            {d}
          </div>
        ))}
        {cells.map((k, i) => {
          if (!k) return <span key={`e${i}`} />
          const rs = byDay.get(k) ?? []
          const late = rs.some((r) => isOverdue(r) || r.is_delayed)
          const label = `${fmtDate(k)}${k === today ? ' (today)' : ''}: ${rs.length ? plural(rs.length, 'receipt') : 'no receipts'}${late ? ', overdue or delayed' : ''}`
          return (
            <button
              key={k}
              type="button"
              className={`cal-day ${k === today ? 'today' : ''} ${k === selected ? 'selected' : ''}`}
              aria-pressed={k === selected}
              aria-label={label}
              title={label}
              onClick={() => onSelect(k === selected ? null : k)}
            >
              {Number(k.slice(8))}
              {rs.length > 0 && <span className={`dot ${late ? 'late' : ''}`} />}
            </button>
          )
        })}
      </div>
      <div className="cal-legend" aria-hidden="true">
        <span>
          <i className="sel" />
          Selected
        </span>
        <span>
          <i className="arr" />
          Arrivals
        </span>
        <span>
          <i className="late" />
          Overdue / delayed
        </span>
      </div>
      <div className="cal-selected" aria-live="polite">
        <h3>
          {selected ? (
            <>
              <span className="accent">Selected</span> · {fmtDate(selected)} · {plural(list.length, 'receipt')}
            </>
          ) : (
            'Next arrivals'
          )}
          {selected && (
            <button className="btn btn-ghost btn-sm push-right" onClick={() => onSelect(null)}>
              Clear
            </button>
          )}
        </h3>
        {!receipts ? (
          <p className="muted small">Loading…</p>
        ) : list.length === 0 ? (
          <p className="muted small">{selected ? 'Nothing arrives this day.' : 'No open receipts.'}</p>
        ) : (
          <ul className="cal-list">
            {list.map((r) => (
              <li key={r.id}>
                <span>
                  <span className="mono strong">{r.receipt_number}</span>{' '}
                  <span className="muted">
                    {r.quantity} × {skuCode(r.sku_id)} → {locCode(r.location_id)}
                  </span>
                  {!selected && <span className="sub">{fmtDate(arrivalDay(r))}</span>}
                </span>
                {isOverdue(r) ? <Badge tone="bad">overdue</Badge> : r.is_delayed ? <Badge tone="warn">delayed</Badge> : <StatusBadge status={r.status} />}
              </li>
            ))}
          </ul>
        )}
        {!complete && receipts && <p className="muted small">Showing the first {receipts.length} open receipts.</p>}
      </div>
    </section>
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
      {r.dependent_lines > 0 && (
        <div className="alert alert-warn" role="note">
          {r.dependent_lines} order line(s) depend on this receipt. Preview to see how their promises move.
        </div>
      )}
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
      <div className="consequence">
        Currently expected <strong>{fmtDateTime(r.expected_arrival_time)}</strong>. Choose an earlier arrival; orders waiting on it
        may get earlier promises.
      </div>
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
      <div className="consequence">
        Removes <strong>{r.quantity} units</strong> of inbound supply.{' '}
        {r.dependent_lines > 0 ? (
          <>
            <strong>{r.dependent_lines} order line(s)</strong> are planned against it and will be re-planned, likely later. Preview to
            see their new promises.
          </>
        ) : (
          'No orders depend on this receipt.'
        )}{' '}
        This cannot be undone.
      </div>
      <Field label="Reason (required)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} autoFocus />
      </Field>
    </ActionDialog>
  )
}

function ReceiveDialog({ r, onClose }: { r: Receipt; onClose: () => void }) {
  const [receive] = useReceiveReceiptMutation()
  const { locCode } = useLookups()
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
      <div className="consequence">
        Adds the received quantity to <strong>on-hand stock at {locCode(r.location_id)}</strong> and closes the receipt. Orders
        waiting on it move to on-hand. Receiving twice is safe: the second attempt changes nothing.
      </div>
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
