import type { Location, OrderDetail, OrderLine, OrderSummary, Page, Sku } from '../api/types'

export const locations: Location[] = [
  { id: 1, code: 'NJ', name: 'New Jersey DC', timezone: 'America/New_York', handling_days: 0, is_active: true, version: 1 },
  { id: 2, code: 'TX', name: 'Texas DC', timezone: 'America/Chicago', handling_days: 1, is_active: true, version: 1 },
]
export const skus: Sku[] = [
  { id: 1, sku_code: 'SKU-A', name: 'Widget A', uom: 'ea', lead_time_days: null, is_active: true, plan_version: 3, version: 1 },
]

export function summary(p: Partial<OrderSummary> = {}): OrderSummary {
  return {
    id: 1,
    order_number: 'SO-1001',
    customer_name: 'Acme',
    customer_id: null,
    priority: 'HIGH',
    status: 'CONFIRMED',
    requested_ship_date: '2026-12-12',
    preferred_location_id: null,
    confirmed_at: '2026-12-09T10:00:00Z',
    closed_at: null,
    promised_date: '2026-12-15',
    risk_score: 75,
    open_exception_count: 1,
    exception_types: ['LATE_VS_REQUESTED'],
    version: 4,
    created_at: '2026-12-09T09:00:00Z',
    ...p,
  }
}

export const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 })

export function line(p: Partial<OrderLine> = {}): OrderLine {
  return {
    id: 11,
    line_no: 1,
    sku_id: 1,
    sku_code: 'SKU-A',
    qty: 10,
    preferred_location_id: null,
    released_qty: 0,
    shipped_qty: 0,
    canceled_qty: 0,
    open_qty: 10,
    planned_location_id: 1,
    allocated_qty: 4,
    pegged_qty: 6,
    short_qty: 0,
    backordered_qty: 6,
    promised_date: '2026-12-15',
    promise_basis: 'INBOUND',
    promise_reason: '4 on hand at NJ; 6 from receipt PO-77 arriving Dec 14, 2026',
    override_date: null,
    override_reason: null,
    effective_promised_date: '2026-12-15',
    deleted: false,
    pegs: [
      { location_id: 1, source_type: 'ON_HAND', receipt_id: null, receipt_number: null, qty: 4, available_date: '2026-12-10' },
      { location_id: 1, source_type: 'RECEIPT', receipt_id: 7, receipt_number: 'PO-77', qty: 6, available_date: '2026-12-14' },
    ],
    ...p,
  }
}

export function detail(p: Partial<OrderDetail> = {}): OrderDetail {
  return { ...summary(), cancel_reason: null, lines: [line()], shipments: [], exceptions: [], ...p }
}
