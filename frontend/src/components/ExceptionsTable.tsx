import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useAcknowledgeExceptionMutation, useResolveExceptionMutation } from '../api/api'
import type { ExceptionItem } from '../api/types'
import { describeException, MANUAL_RESOLVE } from '../lib/exceptions'
import { fmtDateTime } from '../lib/format'
import { ActionDialog, Field } from './ActionDialog'
import { Badge, ExceptionChip, PriorityBadge } from './ui'

type Pending = { kind: 'ack' | 'resolve'; ex: ExceptionItem }

export function ExceptionsTable({ items, showOrder = true }: { items: ExceptionItem[]; showOrder?: boolean }) {
  const [pending, setPending] = useState<Pending | null>(null)
  return (
    <>
      <div className="table-wrap">
        <table className="table" aria-label="Exceptions">
          <thead>
            <tr>
              <th>Type</th>
              {showOrder && <th>Order</th>}
              <th>What happened</th>
              <th>Status</th>
              <th>Detected</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((e) => (
              <tr key={e.id} className={e.status === 'RESOLVED' ? 'dim' : ''}>
                <td>
                  <ExceptionChip type={e.type} />
                </td>
                {showOrder && (
                  <td>
                    <Link to={`/orders/${e.order_id}`}>{e.order_number ?? `#${e.order_id}`}</Link>
                    {e.priority && (
                      <>
                        {' '}
                        <PriorityBadge priority={e.priority} />
                      </>
                    )}
                    <div className="muted small">{e.customer_name}</div>
                  </td>
                )}
                <td>
                  {describeException(e)}
                  {e.ack_note && <div className="muted small">Note: {e.ack_note}</div>}
                  {e.resolution && <div className="muted small">Resolution: {e.resolution}</div>}
                </td>
                <td>
                  <Badge tone={e.status === 'OPEN' ? 'bad' : e.status === 'ACKNOWLEDGED' ? 'warn' : 'muted'}>{e.status}</Badge>
                </td>
                <td>{fmtDateTime(e.first_detected_at)}</td>
                <td className="row-actions">
                  {e.status === 'OPEN' && (
                    <button className="btn btn-small" onClick={() => setPending({ kind: 'ack', ex: e })}>
                      Acknowledge
                    </button>
                  )}
                  {e.status !== 'RESOLVED' && MANUAL_RESOLVE.has(e.type) && (
                    <button className="btn btn-small" onClick={() => setPending({ kind: 'resolve', ex: e })}>
                      Resolve
                    </button>
                  )}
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

function NoteDialog({ pending, onClose }: { pending: Pending; onClose: () => void }) {
  const [ack] = useAcknowledgeExceptionMutation()
  const [resolve] = useResolveExceptionMutation()
  const [note, setNote] = useState('')
  const isAck = pending.kind === 'ack'
  return (
    <ActionDialog
      title={isAck ? 'Acknowledge exception' : 'Resolve exception'}
      onClose={onClose}
      inputsKey={note}
      canSubmit
      applyLabel={isAck ? 'Acknowledge' : 'Resolve'}
      successMessage={isAck ? 'Exception acknowledged.' : 'Exception resolved.'}
      apply={() => (isAck ? ack({ id: pending.ex.id, note }) : resolve({ id: pending.ex.id, note })).unwrap()}
    >
      <p>{describeException(pending.ex)}</p>
      <p className="muted small">
        {isAck
          ? 'Acknowledging marks it as being handled. It still clears automatically once the underlying problem is fixed.'
          : 'This is an event exception; it stays until a planner resolves it.'}
      </p>
      <Field label="Note (optional)">
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} autoFocus />
      </Field>
    </ActionDialog>
  )
}

