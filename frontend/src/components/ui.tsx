import type { ReactNode } from 'react'
import type { ExceptionType, OrderStatus, Priority, PromiseBasis, ReceiptStatus } from '../api/types'
import { EXCEPTION_LABEL } from '../lib/exceptions'

export function Badge({ tone = 'neutral', children, title }: { tone?: string; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  )
}

const STATUS_TONE: Record<OrderStatus | ReceiptStatus, string> = {
  DRAFT: 'neutral',
  CONFIRMED: 'info',
  FULFILLING: 'accent',
  SHIPPED: 'good',
  CANCELED: 'muted',
  PLANNED: 'neutral',
  IN_TRANSIT: 'info',
  RECEIVED: 'good',
}

export const StatusBadge = ({ status }: { status: OrderStatus | ReceiptStatus }) => (
  <Badge tone={STATUS_TONE[status]}>{status.replace('_', ' ')}</Badge>
)

const PRI_TONE: Record<Priority, string> = { HIGH: 'bad', MED: 'warn', LOW: 'neutral' }
export const PriorityBadge = ({ priority }: { priority: Priority }) => <Badge tone={PRI_TONE[priority]}>{priority}</Badge>

const SEVERE: ReadonlySet<ExceptionType> = new Set(['UNPROMISABLE', 'INBOUND_CANCELED', 'HIGH_PRI_NOT_ON_HAND'])
export const ExceptionChip = ({ type }: { type: ExceptionType }) => (
  <Badge tone={SEVERE.has(type) ? 'bad' : 'warn'}>{EXCEPTION_LABEL[type]}</Badge>
)

const BASIS_LABEL: Record<PromiseBasis, string> = {
  ON_HAND: 'On hand',
  INBOUND: 'Inbound',
  ESTIMATED_LEAD_TIME: 'Lead-time estimate',
  UNPROMISABLE: 'Unpromisable',
}
const BASIS_TONE: Record<PromiseBasis, string> = {
  ON_HAND: 'good',
  INBOUND: 'info',
  ESTIMATED_LEAD_TIME: 'warn',
  UNPROMISABLE: 'bad',
}
export const BasisBadge = ({ basis }: { basis: PromiseBasis | null }) =>
  basis ? <Badge tone={BASIS_TONE[basis]}>{BASIS_LABEL[basis]}</Badge> : <span className="muted">—</span>

export function RiskMeter({ score }: { score: number }) {
  const tone = score >= 70 ? 'bad' : score >= 30 ? 'warn' : score > 0 ? 'info' : 'good'
  return (
    <span className={`risk risk-${tone}`} title={`Risk score ${score}`} aria-label={`risk ${score}`}>
      <span className="risk-bar" style={{ width: `${Math.min(100, score)}%` }} />
      <span className="risk-num">{score}</span>
    </span>
  )
}

export const Spinner = ({ label = 'Loading…' }: { label?: string }) => (
  <div className="spinner" role="status">
    <span className="spinner-dot" /> {label}
  </div>
)
