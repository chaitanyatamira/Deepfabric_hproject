import type { PlanChange, PlanLineState } from '../api/types'
import { fmtDate } from '../lib/format'

const promiseOf = (s: PlanLineState | null) => (s ? s.override_date ?? s.promised_date : null)

function Cell({ before, after, fmt = (v) => String(v ?? '—') }: { before: unknown; after: unknown; fmt?: (v: unknown) => string }) {
  const b = fmt(before)
  const a = fmt(after)
  if (b === a) return <td>{a}</td>
  return (
    <td className="changed">
      <s className="muted">{b}</s> → <strong>{a}</strong>
    </td>
  )
}

/** The "what would happen" table shown for dry runs. */
export function PlanChanges({ changes }: { changes: PlanChange[] }) {
  if (!changes.length) {
    return <p className="state state-empty">No promises change. This action does not affect any other order.</p>
  }
  const dateFmt = (v: unknown) => (v ? fmtDate(String(v)) : 'none')
  return (
    <div className="table-wrap">
      <p className="muted">
        {changes.length} line{changes.length === 1 ? '' : 's'} would change:
      </p>
      <table className="table compact" aria-label="Plan changes">
        <thead>
          <tr>
            <th>Order</th>
            <th>Line</th>
            <th>Promise</th>
            <th>Basis</th>
            <th>Location</th>
            <th>On hand</th>
            <th>Short</th>
          </tr>
        </thead>
        <tbody>
          {changes.map((c) => (
            <tr key={c.line_id}>
              <td>{c.order_number}</td>
              <td>#{c.line_id}</td>
              <Cell before={promiseOf(c.before)} after={promiseOf(c.after)} fmt={dateFmt} />
              <Cell before={c.before?.promise_basis} after={c.after?.promise_basis} />
              <Cell before={c.before?.planned_location_id} after={c.after?.planned_location_id} />
              <Cell before={c.before?.allocated_qty} after={c.after?.allocated_qty} />
              <Cell before={c.before?.short_qty} after={c.after?.short_qty} />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
