import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useAcknowledgeExceptionMutation, useResolveExceptionMutation } from '../api/api'
import type { ExceptionItem } from '../api/types'
import { describeException, EXCEPTION_LABEL, MANUAL_RESOLVE } from '../lib/exceptions'
import { age, fmtDateTime } from '../lib/format'
import { ActionDialog, Field } from './ActionDialog'
import { PriorityBadge, SeverityTag, SortTh } from './ui'

type Pending = { kind: 'ack' | 'resolve'; ex: ExceptionItem }

const canAck = (e: ExceptionItem) => e.status === 'OPEN'
const canResolve = (e: ExceptionItem) => e.status !== 'RESOLVED' && MANUAL_RESOLVE.has(e.type)

function StatusText({ e }: { e: ExceptionItem }) {
  if (e.status === 'ACKNOWLEDGED')
    return (
      <span className="status status-muted" title={e.acknowledged_at ? `Acknowledged ${fmtDateTime(e.acknowledged_at)}` : undefined}>
        <span className="status-dot" aria-hidden="true" />
        Acknowledged
      </span>
    )
  if (e.status === 'RESOLVED')
    return (
      <span className="status status-good">
        <span className="status-dot" aria-hidden="true" />
        Resolved
      </span>
    )
  return (
    <span className="status status-open">
      <span className="status-dot" aria-hidden="true" />
      Open
    </span>
  )
}

/** Two fixed slots (Acknowledge, Resolve) so buttons line up down the queue; an empty slot keeps its width. */
function RowActions({ e, onPick }: { e: ExceptionItem; onPick: (p: Pending) => void }) {
  return (
    <div className="ex-actions">
      {canAck(e) ? (
        <button className="btn btn-sm" onClick={() => onPick({ kind: 'ack', ex: e })}>
          Acknowledge
        </button>
      ) : (
        <span className="ex-slot" aria-hidden="true" />
      )}
      {canResolve(e) ? (
        <button className="btn btn-sm" onClick={() => onPick({ kind: 'resolve', ex: e })}>
          Resolve
        </button>
      ) : (
        <span className="ex-slot" aria-hidden="true" />
      )}
    </div>
  )
}

/** The planner work queue: each row reads as a task. */
export interface ExceptionSort {
  sort: string
  onSort: (key: string) => void
}
export interface ExceptionSelection {
  selected: ReadonlySet<number>
  onToggle: (id: number) => void
  onToggleAll: (ids: number[], on: boolean) => void
}

export function ExceptionsTable({
  items,
  showOrder = true,
  sorting,
  selection,
}: {
  items: ExceptionItem[]
  showOrder?: boolean
  sorting?: ExceptionSort
  selection?: ExceptionSelection
}) {
  const [pending, setPending] = useState<Pending | null>(null)
  const selectable = items.filter(canAck).map((e) => e.id)
  const allOn = selectable.length > 0 && selectable.every((id) => selection?.selected.has(id))
  return (
    <>
      <div className="table-wrap">
        <table className="table" aria-label="Exceptions">
          <thead>
            <tr>
              {selection && (
                <th className="col-check">
                  <input
                    type="checkbox"
                    aria-label="Select all open exceptions on this page"
                    checked={allOn}
                    disabled={!selectable.length}
                    onChange={() => selection.onToggleAll(selectable, !allOn)}
                  />
                </th>
              )}
              {sorting ? <SortTh label="Severity" active={sorting.sort === '-risk'} dir="desc" onClick={() => sorting.onSort('-risk')} /> : <th>Severity</th>}
              {showOrder && <th className="col-order">Order</th>}
              <th>What happened</th>
              {sorting ? (
                <SortTh
                  className="col-detected"
                  label="Detected"
                  active={sorting.sort === 'newest' || sorting.sort === 'oldest'}
                  dir={sorting.sort === 'oldest' ? 'asc' : 'desc'}
                  onClick={() => sorting.onSort(sorting.sort === 'newest' ? 'oldest' : 'newest')}
                />
              ) : (
                <th className="col-detected">Detected</th>
              )}
              <th className="col-status">Status</th>
              <th className="col-actions">
                <span className="sr-only">Row actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((e) => (
              <tr key={e.id} className={`${e.status === 'OPEN' ? '' : 'dim'} ${selection?.selected.has(e.id) ? 'row-selected' : ''}`}>
                {selection && (
                  <td className="col-check">
                    {canAck(e) && (
                      <input
                        type="checkbox"
                        aria-label={`Select ${EXCEPTION_LABEL[e.type]} on ${e.order_number ?? e.order_id}`}
                        checked={selection.selected.has(e.id)}
                        onChange={() => selection.onToggle(e.id)}
                      />
                    )}
                  </td>
                )}
                <td>
                  <SeverityTag severity={e.severity} />
                </td>
                {showOrder && (
                  <td className="nowrap col-order">
                    <Link className="order-link" to={`/orders/${e.order_id}`}>
                      {e.order_number ?? `#${e.order_id}`}
                    </Link>{' '}
                    {e.priority && <PriorityBadge priority={e.priority} />}
                    <span className="sub">{e.customer_name}</span>
                  </td>
                )}
                <td className="what">
                  <span className={e.status === 'OPEN' ? 'strong' : ''}>{EXCEPTION_LABEL[e.type]}</span>
                  <span className="sub desc">
                    {describeException(e)}
                  </span>
                  {e.ack_note && <span className="sub">Note: {e.ack_note}</span>}
                  {e.resolution && <span className="sub">Resolution: {e.resolution}</span>}
                  {/* Below ~1100px the status and action columns fold into this cell so the verbs stay on screen. */}
                  <div className="ex-inline">
                    <StatusText e={e} />
                    <span className="muted small">{age(e.first_detected_at)}</span>
                    <RowActions e={e} onPick={setPending} />
                  </div>
                </td>
                <td className="nowrap col-detected" title={fmtDateTime(e.first_detected_at)}>
                  {age(e.first_detected_at)}
                </td>
                <td className="col-status">
                  <StatusText e={e} />
                </td>
                <td className="col-actions">
                  <RowActions e={e} onPick={setPending} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pending && <NoteDialog pending={pending} onClose={() => setPending(null)} />}
    </>
  )
}

/** Compact "needs attention" list for the order page: severity, sentence, and the same actions. */
export function AttentionList({ items }: { items: ExceptionItem[] }) {
  const [pending, setPending] = useState<Pending | null>(null)
  return (
    <>
      <ul className="attention-list" aria-label="Open exceptions">
        {items.map((e) => (
          <li key={e.id} className={`attention-item ${e.status === 'ACKNOWLEDGED' ? 'is-ack' : ''}`}>
            <SeverityTag severity={e.severity} />
            <div className="attention-text">
              <span className="type">{EXCEPTION_LABEL[e.type]}</span>
              {describeException(e)}
              {e.status === 'ACKNOWLEDGED' && <span className="muted small"> · Acknowledged{e.ack_note ? `: ${e.ack_note}` : ''}</span>}
            </div>
            <RowActions e={e} onPick={setPending} />
          </li>
        ))}
      </ul>
      {pending && <NoteDialog pending={pending} onClose={() => setPending(null)} />}
    </>
  )
}

function NoteDialog({ pending, onClose }: { pending: Pending; onClose: () => void }) {
  const [ack] = useAcknowledgeExceptionMutation()
  const [resolve] = useResolveExceptionMutation()
  const [note, setNote] = useState('')
  const isAck = pending.kind === 'ack'
  const e = pending.ex
  return (
    <ActionDialog
      title={isAck ? 'Acknowledge exception' : 'Resolve exception'}
      onClose={onClose}
      inputsKey={note}
      canSubmit
      applyLabel={isAck ? 'Acknowledge' : 'Resolve'}
      successMessage={`${EXCEPTION_LABEL[e.type]} on ${e.order_number ?? `order #${e.order_id}`} ${isAck ? 'acknowledged' : 'resolved'}.`}
      apply={() => (isAck ? ack({ id: e.id, note }) : resolve({ id: e.id, note })).unwrap()}
    >
      <div className="consequence">
        <strong>
          {e.order_number ? `${e.order_number} · ` : ''}
          {EXCEPTION_LABEL[e.type]}
        </strong>
        <div>{describeException(e)}</div>
      </div>
      <p className="small">
        {isAck
          ? 'Acknowledging marks it as being handled; it stays in the queue, de-emphasised. It still clears automatically once the underlying problem is fixed.'
          : 'This is an event exception: it stays until a planner resolves it. Resolving removes it from the active queue.'}
      </p>
      <Field label="Note (optional)">
        <input value={note} onChange={(ev) => setNote(ev.target.value)} maxLength={500} autoFocus placeholder={isAck ? 'e.g. Chasing carrier' : ''} />
      </Field>
    </ActionDialog>
  )
}
