import type { ExceptionItem, ExceptionType } from '../api/types'
import { fmtDate, plural } from './format'

export const EXCEPTION_LABEL: Record<ExceptionType, string> = {
  UNPROMISABLE: 'Unpromisable',
  INBOUND_CANCELED: 'Inbound canceled',
  HIGH_PRI_NOT_ON_HAND: 'High priority not on hand',
  LATE_VS_REQUESTED: 'Late vs requested',
  INBOUND_DELAYED: 'Inbound delayed',
  RECEIPT_OVERDUE: 'Receipt overdue',
  PROMISE_SLIPPED: 'Promise slipped',
  BACKORDERED: 'Backordered',
  OVERRIDE_UNSUPPORTED: 'Override unsupported',
}

export const EXCEPTION_TYPES = Object.keys(EXCEPTION_LABEL) as ExceptionType[]

/** Event exceptions stay until a planner resolves them; condition exceptions clear themselves. */
export const MANUAL_RESOLVE: ReadonlySet<ExceptionType> = new Set(['PROMISE_SLIPPED', 'INBOUND_CANCELED'])

type D = Record<string, unknown>
const s = (v: unknown) => (v == null ? '' : String(v))
const n = (v: unknown) => (typeof v === 'number' ? v : Number(v ?? 0))

/** One sentence a planner can act on, built from the exception's details payload. */
export function describeException(e: Pick<ExceptionItem, 'type' | 'details'>): string {
  const d: D = e.details ?? {}
  switch (e.type) {
    case 'UNPROMISABLE':
      return `${plural(n(d.short_qty), 'unit')} short with no inbound supply and no lead time — no date can be promised.`
    case 'HIGH_PRI_NOT_ON_HAND':
      return `High-priority line: only ${n(d.allocated_qty)} of ${n(d.open_qty)} open units are covered by stock on hand.`
    case 'LATE_VS_REQUESTED':
      return `Promised ${fmtDate(s(d.effective_promised_date))}, ${plural(n(d.days_late), 'day')} after the requested ship date ${fmtDate(s(d.requested_ship_date))}.`
    case 'INBOUND_DELAYED':
      return d.overdue
        ? `Depends on receipt ${s(d.receipt_number)}, which was due ${fmtDate(s(d.expected_arrival))} and has not arrived.`
        : `Depends on receipt ${s(d.receipt_number)}, now expected ${fmtDate(s(d.expected_arrival))} (originally ${fmtDate(s(d.original_arrival))}).`
    case 'RECEIPT_OVERDUE':
      return `Receipt ${s(d.receipt_number)} was expected ${fmtDate(s(d.expected_arrival))} and is overdue; the plan assumes it arrives today.`
    case 'PROMISE_SLIPPED': {
      const base = d.baseline ? ` (first promised ${fmtDate(s(d.baseline))})` : ''
      return `Promise moved from ${fmtDate(s(d.previous_promise))} to ${d.new_promise ? fmtDate(s(d.new_promise)) : 'no date'}${base}.`
    }
    case 'INBOUND_CANCELED': {
      const ids = Array.isArray(d.receipt_ids) ? d.receipt_ids.length : 1
      return `${plural(ids, 'pegged receipt')} canceled; the line was re-planned against remaining supply.`
    }
    case 'BACKORDERED': {
      const alts = Array.isArray(d.alternatives) ? (d.alternatives as { code: string; atp_today: number }[]) : []
      const alt = alts.length ? ` Available now at ${alts.map((a) => `${a.code} (${a.atp_today})`).join(', ')}.` : ''
      return `${plural(n(d.short_qty) + n(d.pegged_qty), 'unit')} waiting on future supply (${n(d.pegged_qty)} inbound, ${n(d.short_qty)} uncovered).${alt}`
    }
    case 'OVERRIDE_UNSUPPORTED':
      return `Manual promise ${fmtDate(s(d.override_date))} is earlier than supply supports (${d.computed_promised_date ? fmtDate(s(d.computed_promised_date)) : 'no date'}).`
    default:
      return String(e.type)
  }
}

/** Mirrors backend SEVERITY (RULES §9): 5 is the most urgent. */
export const SEVERITY: Record<ExceptionType, number> = {
  UNPROMISABLE: 5,
  INBOUND_CANCELED: 5,
  HIGH_PRI_NOT_ON_HAND: 4,
  LATE_VS_REQUESTED: 4,
  INBOUND_DELAYED: 3,
  RECEIPT_OVERDUE: 3,
  PROMISE_SLIPPED: 3,
  BACKORDERED: 2,
  OVERRIDE_UNSUPPORTED: 2,
}

export const SEVERITY_LABEL: Record<number, string> = { 5: 'Critical', 4: 'High', 3: 'Medium', 2: 'Low', 1: 'Info' }

/** The most urgent type in a list (ties keep the first). */
export function mostSevere(types: ExceptionType[]): ExceptionType | null {
  return types.reduce<ExceptionType | null>((best, t) => (best == null || SEVERITY[t] > SEVERITY[best] ? t : best), null)
}
