import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useAcknowledgeExceptionMutation, useExceptionsQuery, type ExceptionListArgs } from '../api/api'
import type { ExceptionType, Priority } from '../api/types'
import { ActionDialog, Field } from '../components/ActionDialog'
import { DataState } from '../components/DataState'
import { ExceptionsTable } from '../components/ExceptionsTable'
import { Pagination } from '../components/Pagination'
import { KpiStrip, PageHeader, Segmented, TablePanel, type Kpi } from '../components/ui'
import { EXCEPTION_LABEL, EXCEPTION_TYPES, SEVERITY } from '../lib/exceptions'
import { age, plural } from '../lib/format'
import { isToday } from '../lib/liveData'

const LIMIT = 50
/** Large enough for a whole active queue; counts are only shown when the queue fits in one call. */
const COUNT_LIMIT = 200
type StatusFilter = NonNullable<ExceptionListArgs['status']>

const STATUS_TABS: { value: StatusFilter; label: string }[] = [
  { value: 'ACTIVE', label: 'Active' },
  { value: 'OPEN', label: 'Open' },
  { value: 'ACKNOWLEDGED', label: 'Acknowledged' },
  { value: 'RESOLVED', label: 'Resolved' },
  { value: 'ALL', label: 'All' },
]
const STATUS_TITLE: Record<StatusFilter, string> = {
  ACTIVE: 'Active work',
  OPEN: 'Open',
  ACKNOWLEDGED: 'Acknowledged',
  RESOLVED: 'Resolved',
  ALL: 'All exceptions',
}

const BY_SEVERITY = [...EXCEPTION_TYPES].sort((a, b) => SEVERITY[b] - SEVERITY[a])

export function ExceptionsPage() {
  const [sp, setSp] = useSearchParams()
  const args: ExceptionListArgs = {
    status: (sp.get('status') as StatusFilter) ?? 'ACTIVE',
    type: sp.getAll('type') as ExceptionType[],
    priority: sp.getAll('priority') as Priority[],
    sort: sp.get('sort') ?? '-risk',
    limit: LIMIT,
    offset: Number(sp.get('offset') ?? 0),
  }
  const set = (k: string, v: string, keepOffset = false) => {
    const next = new URLSearchParams(sp)
    if (v) next.set(k, v)
    else next.delete(k)
    if (!keepOffset) next.delete('offset')
    setSp(next, { replace: true })
  }
  const { data, isLoading, isFetching, error, refetch } = useExceptionsQuery(args)

  // Per-type counts for the quick filters, within the current status/priority (ignoring the type filter itself).
  const countArgs: ExceptionListArgs = { status: args.status, priority: args.priority, sort: '-risk', limit: COUNT_LIMIT }
  const { data: forCounts } = useExceptionsQuery(countArgs)
  const counts = useMemo(() => {
    if (!forCounts || forCounts.total > forCounts.items.length) return null
    const m = new Map<ExceptionType, number>()
    for (const e of forCounts.items) m.set(e.type, (m.get(e.type) ?? 0) + 1)
    return m
  }, [forCounts])
  const activeType = args.type?.[0] ?? ''
  const typeChips = counts ? BY_SEVERITY.filter((t) => (counts.get(t) ?? 0) > 0 || t === activeType) : BY_SEVERITY
  const anyFilter = !!activeType || !!args.priority?.length

  const kpis = useExceptionKpis()
  // Reconcile the table count with the nav badge / Open KPI: active = open + acknowledged.
  const openTotal = useExceptionsQuery({ status: 'OPEN', limit: 1 }).data?.total
  const ackTotal = useExceptionsQuery({ status: 'ACKNOWLEDGED', limit: 1 }).data?.total
  const countText =
    data && args.status === 'ACTIVE' && !anyFilter && openTotal != null && ackTotal != null && openTotal + ackTotal === data.total
      ? `${data.total} · ${openTotal} open, ${ackTotal} acknowledged`
      : plural(data?.total ?? 0, 'exception')

  // Bulk acknowledge: uses the same per-exception endpoint as the row button.
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [bulkOpen, setBulkOpen] = useState(false)
  const pageIds = new Set((data?.items ?? []).filter((e) => e.status === 'OPEN').map((e) => e.id))
  const selectedOnPage = [...selected].filter((id) => pageIds.has(id))

  return (
    <div className="page">
      <PageHeader
        title="Exceptions"
        description="Your work queue: problems with promised dates, most severe first. Acknowledge what you're handling; event exceptions need an explicit resolve."
      />

      <KpiStrip label="Exception summary" items={kpis} />

      <Segmented label="Status" options={STATUS_TABS} value={args.status ?? 'ACTIVE'} onChange={(v) => (setSelected(new Set()), set('status', v === 'ACTIVE' ? '' : v))} />

      <section className="toolbar" aria-label="Filters">
        <div className="chip-row" role="group" aria-label="Exception type">
          <button type="button" className={`chip ${activeType ? '' : 'on'}`} aria-pressed={!activeType} onClick={() => set('type', '')}>
            All types {forCounts && counts && <span className="count">{forCounts.total}</span>}
          </button>
          {typeChips.map((t) => (
            <button key={t} type="button" className={`chip ${activeType === t ? 'on' : ''}`} aria-pressed={activeType === t} onClick={() => set('type', activeType === t ? '' : t)}>
              {EXCEPTION_LABEL[t]}
              {counts && <span className="count">{counts.get(t) ?? 0}</span>}
            </button>
          ))}
        </div>
      </section>

      <TablePanel
        title={STATUS_TITLE[args.status ?? 'ACTIVE']}
        count={data ? countText : undefined}
        tools={
          <>
            {selectedOnPage.length > 0 && (
              <button className="btn btn-sm btn-primary" onClick={() => setBulkOpen(true)}>
                Acknowledge {selectedOnPage.length} selected
              </button>
            )}
            <label className="field">
              <span className="field-label">Priority</span>
              <select value={args.priority?.[0] ?? ''} onChange={(e) => set('priority', e.target.value)}>
                <option value="">Any</option>
                <option value="HIGH">High</option>
                <option value="MED">Med</option>
                <option value="LOW">Low</option>
              </select>
            </label>
            {anyFilter && (
              <button
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  const next = new URLSearchParams(sp)
                  next.delete('type')
                  next.delete('priority')
                  next.delete('offset')
                  setSp(next, { replace: true })
                }}
              >
                Clear filters
              </button>
            )}
          </>
        }
      >
        <DataState
          isLoading={isLoading}
          error={error}
          onRetry={refetch}
          isEmpty={data?.items.length === 0}
          empty={
            args.status === 'ACTIVE' && !anyFilter ? 'No active exceptions. Every confirmed order has a supported promise.' : 'No exceptions match these filters.'
          }
        >
          <div className={isFetching ? 'refreshing' : ''}>
            <ExceptionsTable
              items={data?.items ?? []}
              sorting={{ sort: args.sort ?? '-risk', onSort: (k) => set('sort', k === '-risk' ? '' : k) }}
              selection={{
                selected,
                onToggle: (id) =>
                  setSelected((s) => {
                    const n = new Set(s)
                    if (n.has(id)) n.delete(id)
                    else n.add(id)
                    return n
                  }),
                onToggleAll: (ids, on) =>
                  setSelected((s) => {
                    const n = new Set(s)
                    ids.forEach((id) => (on ? n.add(id) : n.delete(id)))
                    return n
                  }),
              }}
            />
          </div>
          {data && (
            <div className="panel-foot">
              <Pagination total={data.total} limit={data.limit} offset={data.offset} noun="exception" onChange={(o) => set('offset', String(o), true)} />
            </div>
          )}
        </DataState>
      </TablePanel>
      {bulkOpen && (
        <BulkAckDialog
          ids={selectedOnPage}
          onClose={() => setBulkOpen(false)}
          onDone={() => setSelected((s) => new Set([...s].filter((id) => !selectedOnPage.includes(id))))}
        />
      )}
    </div>
  )
}

function BulkAckDialog({ ids, onClose, onDone }: { ids: number[]; onClose: () => void; onDone: () => void }) {
  const [ack] = useAcknowledgeExceptionMutation()
  const [note, setNote] = useState('')
  return (
    <ActionDialog
      title={`Acknowledge ${plural(ids.length, 'exception')}`}
      onClose={onClose}
      inputsKey={note}
      canSubmit={ids.length > 0}
      applyLabel={`Acknowledge ${ids.length}`}
      successMessage={`${plural(ids.length, 'exception')} acknowledged.`}
      apply={async () => {
        // One call per exception, in order; stop at the first failure so the error is shown.
        for (const id of ids) await ack({ id, note }).unwrap()
        onDone()
      }}
    >
      <div className="consequence">
        Marks <strong>{plural(ids.length, 'open exception')}</strong> as being handled. They stay in the active queue, de-emphasised, and
        still clear automatically once the underlying problem is fixed.
      </div>
      <Field label="Note for all (optional)">
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} autoFocus placeholder="e.g. Chasing supplier" />
      </Field>
    </ActionDialog>
  )
}

/** Numbers from real list totals; "today" counts read timestamps from the API rows. */
function useExceptionKpis(): Kpi[] {
  const open = useExceptionsQuery({ status: 'OPEN', limit: 1 }).data?.total
  const critical = useExceptionsQuery({ status: 'ACTIVE', type: ['UNPROMISABLE', 'INBOUND_CANCELED'], limit: 1 }).data?.total
  const acked = useExceptionsQuery({ status: 'ACKNOWLEDGED', limit: 1 }).data?.total
  const active = useExceptionsQuery({ status: 'ACTIVE', sort: '-risk', limit: COUNT_LIMIT }).data
  const resolved = useExceptionsQuery({ status: 'RESOLVED', sort: 'newest', limit: COUNT_LIMIT }).data
  const activeComplete = !!active && active.total <= active.items.length
  const newToday = activeComplete ? active.items.filter((e) => isToday(e.first_detected_at)).length : undefined
  const oldestOpen = active?.items
    .filter((e) => e.status === 'OPEN')
    .reduce<string | null>((m, e) => (m == null || e.first_detected_at < m ? e.first_detected_at : m), null)
  // Sorted newest first: once a row is older than today, the rest are too.
  const resolvedToday = resolved ? resolved.items.filter((e) => isToday(e.resolved_at)).length : undefined
  return [
    { label: 'Open', value: open, tone: 'total', sub: oldestOpen ? `oldest detected ${age(oldestOpen)}` : undefined, to: '/exceptions?status=OPEN' },
    { label: 'Critical', value: critical, tone: 'bad', sub: 'unpromisable or inbound canceled', to: '/exceptions?type=UNPROMISABLE&type=INBOUND_CANCELED' },
    { label: 'Acknowledged', value: acked, tone: 'muted', sub: 'being handled', to: '/exceptions?status=ACKNOWLEDGED' },
    { label: 'New today', value: newToday, tone: 'warn', sub: 'detected since midnight', to: '/exceptions?sort=newest' },
    { label: 'Resolved today', value: resolvedToday, tone: 'good', sub: 'manually or automatically', to: '/exceptions?status=RESOLVED' },
  ]
}
