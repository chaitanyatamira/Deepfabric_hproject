import type { PlanChange, PlanLineState, PromiseBasis } from '../api/types'
import { daysBetween, fmtDate, plural } from '../lib/format'
import { useLookups } from '../lib/lookups'

const promiseOf = (s: PlanLineState | null) => (s ? s.override_date ?? s.promised_date : null)

const BASIS: Record<PromiseBasis, string> = {
  ON_HAND: 'On hand',
  INBOUND: 'Inbound',
  ESTIMATED_LEAD_TIME: 'Lead-time est.',
  UNPROMISABLE: 'Unpromisable',
}

type Direction = 'later' | 'earlier' | 'same'

/** Later = worse for the customer. Losing a date entirely counts as later. */
function direction(c: PlanChange): { dir: Direction; days: number | null } {
  const b = promiseOf(c.before)
  const a = promiseOf(c.after)
  if (b === a) return { dir: 'same', days: 0 }
  if (b && a) {
    const d = daysBetween(b, a)
    return { dir: d > 0 ? 'later' : 'earlier', days: Math.abs(d) }
  }
  if (b && !a) return { dir: 'later', days: null }
  return { dir: 'earlier', days: null }
}

function Cell({ before, after, fmt = (v) => String(v ?? '—'), numeric }: { before: unknown; after: unknown; fmt?: (v: unknown) => string; numeric?: boolean }) {
  const b = fmt(before)
  const a = fmt(after)
  if (b === a) return <td className={numeric ? 'num' : undefined}>{a}</td>
  return (
    <td className={`changed ${numeric ? 'num' : ''}`}>
      <s className="was">{b}</s>
      <span className="arrow" aria-label="becomes">
        →
      </span>
      <strong>{a}</strong>
    </td>
  )
}

/** The "what would happen" table shown for dry runs. */
export function PlanChanges({ changes }: { changes: PlanChange[] }) {
  const { locCode, skuCode } = useLookups()
  if (!changes.length) {
    return <p className="empty empty-inline">No promises change. This action does not affect any other order.</p>
  }
  const dateFmt = (v: unknown) => (v ? fmtDate(String(v)) : 'no date')
  const rows = changes.map((c) => ({ c, ...direction(c) }))
  const later = rows.filter((r) => r.dir === 'later').length
  const earlier = rows.filter((r) => r.dir === 'earlier').length
  return (
    <div className="plan-changes">
      <p className="plan-summary">
        {plural(changes.length, 'line')} would change
        {later > 0 && (
          <>
            {' · '}
            <span className="text-bad">
              <span aria-hidden="true">▼ </span>
              {later} later
            </span>
          </>
        )}
        {earlier > 0 && (
          <>
            {' · '}
            <span className="text-good">
              <span aria-hidden="true">▲ </span>
              {earlier} earlier
            </span>
          </>
        )}
        {later + earlier < changes.length && <span className="muted"> · {changes.length - later - earlier} same date, plan changed</span>}
      </p>
      <div className="table-wrap scroll">
        <table className="table table-compact" aria-label="Plan changes">
          <thead>
            <tr>
              <th>Order</th>
              <th>SKU</th>
              <th>Promise</th>
              <th>Effect</th>
              <th>Basis</th>
              <th>Ships from</th>
              <th className="num">On hand</th>
              <th className="num">Short</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ c, dir, days }) => (
              <tr key={c.line_id} className={`pc-${dir}`}>
                <td className="mono">{c.order_number}</td>
                <td className="mono muted">{skuCode(c.sku_id)}</td>
                <Cell before={promiseOf(c.before)} after={promiseOf(c.after)} fmt={dateFmt} />
                <td className="nowrap">
                  {dir === 'later' && <span className="text-bad">{days != null ? `${plural(days, 'day')} later` : 'loses its date'}</span>}
                  {dir === 'earlier' && <span className="text-good">{days != null ? `${plural(days, 'day')} earlier` : 'gets a date'}</span>}
                  {dir === 'same' && <span className="muted">same date</span>}
                </td>
                <Cell
                  before={c.before?.promise_basis}
                  after={c.after?.promise_basis}
                  fmt={(v) => (v ? BASIS[v as PromiseBasis] ?? String(v) : '—')}
                />
                <Cell before={c.before?.planned_location_id} after={c.after?.planned_location_id} fmt={(v) => (v == null ? '—' : locCode(Number(v)))} />
                <Cell before={c.before?.allocated_qty} after={c.after?.allocated_qty} numeric />
                <Cell before={c.before?.short_qty} after={c.after?.short_qty} numeric />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
