import { useEffect, useRef, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { ExceptionType, OrderStatus, Priority, PromiseBasis, ReceiptStatus } from '../api/types'
import { EXCEPTION_LABEL, SEVERITY, SEVERITY_LABEL } from '../lib/exceptions'
import { IconChevronRight, IconSearch, SortArrows } from './icons'

export function Badge({ tone = 'neutral', children, title }: { tone?: string; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  )
}

// ------------------------------------------------------------------------------------------- statuses

const STATUS_TONE: Record<OrderStatus | ReceiptStatus, string> = {
  DRAFT: 'neutral',
  CONFIRMED: 'blue',
  FULFILLING: 'purple',
  SHIPPED: 'good',
  CANCELED: 'bad',
  PLANNED: 'neutral',
  IN_TRANSIT: 'info',
  RECEIVED: 'good',
}

const STATUS_LABEL: Record<OrderStatus | ReceiptStatus, string> = {
  DRAFT: 'Draft',
  CONFIRMED: 'Confirmed',
  FULFILLING: 'Fulfilling',
  SHIPPED: 'Shipped',
  CANCELED: 'Canceled',
  PLANNED: 'Planned',
  IN_TRANSIT: 'In transit',
  RECEIVED: 'Received',
}

/** Text status with a small shape cue; the word carries the meaning, the dot is secondary. */
export const StatusBadge = ({ status }: { status: OrderStatus | ReceiptStatus }) => (
  <span className={`status status-${STATUS_TONE[status]} status-s-${status.toLowerCase()}`}>
    <span className="status-dot" aria-hidden="true" />
    {STATUS_LABEL[status]}
  </span>
)

// ------------------------------------------------------------------------------------------- priority

const PRI_LEVEL: Record<Priority, number> = { HIGH: 3, MED: 2, LOW: 1 }
const PRI_LABEL: Record<Priority, string> = { HIGH: 'High', MED: 'Med', LOW: 'Low' }

/** Signal-strength glyph (3 bars) plus the word. */
export const PriorityBadge = ({ priority }: { priority: Priority }) => {
  const level = PRI_LEVEL[priority]
  return (
    <span className={`pri pri-${priority.toLowerCase()}`} title={`${PRI_LABEL[priority]} priority`}>
      <svg className="pri-bars" width="12" height="10" viewBox="0 0 12 10" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <rect key={i} x={i * 4} y={6 - i * 3} width="3" height={4 + i * 3} rx="0.5" className={i < level ? 'on' : 'off'} />
        ))}
      </svg>
      {PRI_LABEL[priority]}
    </span>
  )
}

// ------------------------------------------------------------------------------------------- exceptions

export const SeverityTag = ({ severity }: { severity: number }) => (
  <span className={`sev sev-${severity}`} title={`Severity ${severity} of 5`}>
    <span className="sev-num">{severity}</span>
    <span className="sev-word">{SEVERITY_LABEL[severity] ?? ''}</span>
  </span>
)

export const ExceptionChip = ({ type }: { type: ExceptionType }) => (
  <span className={`exc exc-${SEVERITY[type]}`} title={`Severity ${SEVERITY[type]}`}>
    {EXCEPTION_LABEL[type]}
  </span>
)

// ------------------------------------------------------------------------------------------- promise basis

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

// ------------------------------------------------------------------------------------------- risk

export const riskTone = (score: number) => (score >= 50 ? 'bad' : score >= 30 ? 'warn' : score > 0 ? 'info' : 'good')
const RISK_WORD: Record<string, string> = { bad: 'Critical', warn: 'At risk', info: 'Watch', good: 'No exceptions' }

/** Number + short word + a thin proportional bar. */
export function RiskMeter({ score, showWord = true }: { score: number; showWord?: boolean }) {
  const tone = riskTone(score)
  return (
    <span className={`risk risk-${tone}`} title={`Risk score ${score}: ${RISK_WORD[tone]}`} aria-label={`risk ${score}`}>
      <span className="risk-num">{score}</span>
      <span className="risk-track" aria-hidden="true">
        <span className="risk-fill" style={{ width: `${Math.max(score > 0 ? 6 : 0, Math.min(100, score))}%` }} />
      </span>
      {showWord && <span className="risk-word">{RISK_WORD[tone]}</span>}
    </span>
  )
}

// ------------------------------------------------------------------------------------------- page scaffolding

export type Crumb = { label: string; to?: string }

/** "Control Tower > Orders > SO-1011": muted trail, last item dark. */
export function Breadcrumbs({ items }: { items: Crumb[] }) {
  const all = items
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      <ol>
        {all.map((c, i) => {
          const last = i === all.length - 1
          return (
            <li key={i}>
              {last || !c.to ? (
                <span aria-current={last ? 'page' : undefined}>{c.label}</span>
              ) : (
                <Link to={c.to}>{c.label}</Link>
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}

export function PageHeader({
  title,
  description,
  actions,
  crumbs,
  meta,
}: {
  title: ReactNode
  description?: ReactNode
  actions?: ReactNode
  /** Trail for detail pages, e.g. Locations > MH-01. Top-level pages have none: the sidebar already shows where you are. */
  crumbs?: Crumb[]
  meta?: ReactNode
}) {
  const trail = crumbs ?? []
  return (
    <header className="page-header">
      {trail.length > 1 && (
        <div className="page-header-top">
          <Breadcrumbs items={trail} />
        </div>
      )}
      <div className="page-header-row">
        <div className="page-header-text">
          <h1>{title}</h1>
          {description && <p className="page-desc">{description}</p>}
        </div>
        {actions && <div className="page-actions">{actions}</div>}
      </div>
      {meta}
    </header>
  )
}

export type KpiTone = 'total' | 'bad' | 'warn' | 'good' | 'muted'
export type Kpi = {
  label: string
  value: number | string | undefined
  /** A real fact under the number (never a fabricated trend). */
  sub?: ReactNode
  to?: string
  /**
   * Meaning, used the same way app-wide: total (indigo accent, neutral number), bad (red: late, critical),
   * warn (amber: unpromisable, delayed), good (green: done, healthy), muted (slate: drafts, inactive).
   */
  tone?: KpiTone
}

/**
 * A row of cards, one per figure. Colour is an accent (top rule + dot) and, for bad/warn/good, the number;
 * the label always states the meaning. Values come straight from API data.
 */
export function KpiStrip({ items, label, compact = false }: { items: Kpi[]; label: string; compact?: boolean }) {
  return (
    <section className={`kpis ${compact ? 'kpis-compact' : ''}`} aria-label={label}>
      {items.map((k) => {
        const tone = k.tone ?? 'total'
        // A zero "late" count is good news, not an alarm: only colour the number when there is something to see.
        const colourNumber = (tone === 'bad' || tone === 'warn' || tone === 'good') && !!k.value
        const body = (
          <>
            <span className="kpi-head">
              <span className="kpi-dot" aria-hidden="true">
                <i />
              </span>
              <span className="kpi-label">{k.label}</span>
              {k.to && (
                <span className="kpi-go" aria-hidden="true">
                  <IconChevronRight />
                </span>
              )}
            </span>
            <span className={`kpi-value ${colourNumber ? `kpi-num-${tone}` : ''}`}>{k.value ?? '–'}</span>
            {!compact || k.sub != null ? (
              <span className="kpi-sub" title={typeof k.sub === 'string' ? k.sub : undefined}>
                {k.sub ?? '\u00a0'}
              </span>
            ) : null}
          </>
        )
        return k.to ? (
          <Link key={k.label} className={`kpi kpi-link kpi-${tone}`} to={k.to} title={`Show ${k.label.toLowerCase()}`}>
            {body}
          </Link>
        ) : (
          <div key={k.label} className={`kpi kpi-${tone}`}>
            {body}
          </div>
        )
      })}
    </section>
  )
}

/** Column header that drives server-side sorting. */
export function SortTh({
  label,
  active,
  dir,
  onClick,
  className,
}: {
  label: string
  active: boolean
  dir: 'asc' | 'desc'
  onClick: () => void
  className?: string
}) {
  return (
    <th className={className} aria-sort={active ? (dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
      <button type="button" className={`th-sort ${active ? 'on' : ''}`} onClick={onClick}>
        {label}
        <SortArrows dir={active ? dir : null} />
      </button>
    </th>
  )
}

/** Count pill used next to panel titles ("37 open"). */
export const CountPill = ({ children }: { children: ReactNode }) => <span className="count-pill">{children}</span>

export function SectionHeader({ title, count, actions, id }: { title: ReactNode; count?: number; actions?: ReactNode; id?: string }) {
  return (
    <div className="section-head">
      <h2 id={id}>
        {title}
        {count != null && <CountPill>{count}</CountPill>}
      </h2>
      {actions && <div className="actions">{actions}</div>}
    </div>
  )
}

/** Single-choice segmented control (tabs-like filters that live in the URL). */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: { value: T; label: ReactNode }[]
  value: T
  onChange: (v: T) => void
}) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" className={o.value === value ? 'on' : ''} aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

export const Spinner = ({ label = 'Loading…' }: { label?: string }) => (
  <div className="spinner" role="status">
    <span className="spinner-ring" aria-hidden="true" /> {label}
  </div>
)

/** Placeholder rows while a table loads; keeps the layout from jumping. */
export const Skeleton = ({ rows = 6 }: { rows?: number }) => (
  <div className="skeleton" role="status" aria-label="Loading">
    {Array.from({ length: rows }, (_, i) => (
      <div key={i} className="skeleton-row">
        <span style={{ width: '12%' }} />
        <span style={{ width: `${28 - (i % 3) * 5}%` }} />
        <span style={{ width: '10%' }} />
        <span style={{ width: `${18 + (i % 2) * 6}%` }} />
      </div>
    ))}
  </div>
)

export const SearchIcon = () => <IconSearch size={14} />

export const ActiveText = ({ on }: { on: boolean }) => (
  <span className={`status ${on ? 'status-good' : 'status-muted'}`}>
    <span className="status-dot" aria-hidden="true" />
    {on ? 'Active' : 'Inactive'}
  </span>
)

/** Disclosure menu: closes after a choice, on outside click and on Escape. */
export function Menu({ label, children }: { label: string; children: ReactNode }) {
  const ref = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const close = (e: Event) => {
      const el = ref.current
      if (!el?.open) return
      if (e instanceof KeyboardEvent) {
        if (e.key === 'Escape') {
          el.open = false
          el.querySelector('summary')?.focus()
        }
      } else if (!el.contains(e.target as Node)) el.open = false
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [])
  return (
    <details className="menu" ref={ref}>
      <summary className="btn btn-sm">{label}</summary>
      <div
        className="menu-items"
        onClick={(e) => {
          if ((e.target as HTMLElement).closest('button') && ref.current) ref.current.open = false
        }}
      >
        {children}
      </div>
    </details>
  )
}

/** A bordered panel with a header row (title + count pill + tools) and a table underneath. */
export function TablePanel({ title, count, tools, children, label }: { title: ReactNode; count?: ReactNode; tools?: ReactNode; children: ReactNode; label?: string }) {
  return (
    <section className="table-panel" aria-label={label}>
      <div className="panel-head">
        <h2>
          {title}
          {count != null && <CountPill>{count}</CountPill>}
        </h2>
        {tools && <div className="panel-tools">{tools}</div>}
      </div>
      {children}
    </section>
  )
}

/** Download rows as CSV (client-side, from data already on screen). */
export function downloadCsv(filename: string, header: string[], rows: (string | number | null | undefined)[][]) {
  const esc = (v: string | number | null | undefined) => {
    const t = v == null ? '' : String(v)
    return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t
  }
  const csv = [header, ...rows].map((r) => r.map(esc).join(',')).join('\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
