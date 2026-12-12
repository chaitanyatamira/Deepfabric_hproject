import type { OrderLine } from '../api/types'
import { fmtDate } from '../lib/format'

/** Where the inbound part of a line comes from: "PO-77, Dec 14, 2026" or "PO-1, PO-2 · last Dec 20, 2026". */
function inboundRef(line: OrderLine): string | null {
  const receipts = line.pegs.filter((p) => p.source_type === 'RECEIPT')
  if (!receipts.length) return null
  const numbers = [...new Set(receipts.map((p) => p.receipt_number ?? `#${p.receipt_id}`))]
  const last = receipts.reduce((m, p) => (p.available_date > m ? p.available_date : m), receipts[0].available_date)
  return numbers.length === 1 ? `${numbers[0]}, ${fmtDate(last)}` : `${numbers.join(', ')} · last ${fmtDate(last)}`
}

/**
 * Ordered quantity as one bar: shipped | released | on hand | inbound | short, each with a numeric label,
 * so the split never relies on color alone.
 */
export function AllocationBar({ line, planned }: { line: OrderLine; planned: boolean }) {
  const total = Math.max(1, line.qty - line.canceled_qty)
  const segs = [
    { key: 'shipped', qty: line.shipped_qty, label: 'shipped' },
    { key: 'released', qty: line.released_qty, label: 'released' },
    ...(planned
      ? [
          { key: 'onhand', qty: line.allocated_qty, label: 'on hand' },
          { key: 'inbound', qty: line.pegged_qty, label: 'inbound' },
          { key: 'short', qty: line.short_qty, label: 'short' },
        ]
      : []),
  ]
  const ref = planned ? inboundRef(line) : null
  const summary = segs
    .filter((s) => s.qty > 0)
    .map((s) => `${s.qty} ${s.label}`)
    .join(', ')
  return (
    <div className="alloc">
      <div className="alloc-bar" aria-hidden="true" title={summary ? `Of ${total}: ${summary}` : 'Not planned'}>
        {segs.map((s) => (s.qty > 0 ? <span key={s.key} className={`alloc-seg ${s.key}`} style={{ width: `${(s.qty / total) * 100}%` }} /> : null))}
      </div>
      <div className="alloc-legend">
        {line.shipped_qty > 0 && (
          <span>
            <i aria-hidden="true" className="shipped" />
            {line.shipped_qty} shipped
          </span>
        )}
        {line.released_qty > 0 && (
          <span>
            <i aria-hidden="true" className="released" />
            {line.released_qty} released
          </span>
        )}
        {planned && (
          <>
            <span>
              <i aria-hidden="true" className="onhand" />
              {line.allocated_qty} on hand
            </span>
            {(line.pegged_qty > 0 || line.allocated_qty === 0) && (
            <span>
              <i aria-hidden="true" className="inbound" />
              {line.pegged_qty} inbound
              {ref && <span className="ref">({ref})</span>}
            </span>
            )}
            {line.short_qty > 0 && (
              <span className="short-txt">
                <i aria-hidden="true" className="short" />
                {line.short_qty} short
              </span>
            )}
          </>
        )}
        {!planned && line.shipped_qty === 0 && line.released_qty === 0 && <span className="muted">Not planned</span>}
      </div>
    </div>
  )
}
