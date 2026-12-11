import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useExceptionSummaryMutation } from '../api/api'
import type { AiActionKind, ExceptionSummaryResult, OrderDetail, OrderLine } from '../api/types'
import { parseError } from '../lib/errors'
import { fmtDateTime } from '../lib/format'
import { Badge } from './ui'

/** The line dialogs a suggestion can open. The planner still previews and confirms there. */
export type SuggestedDialog = 'reassign' | 'release' | 'override'

const KIND_LABEL: Record<AiActionKind, string> = {
  EXPEDITE_RECEIPT: 'Expedite receipt',
  REASSIGN_LOCATION: 'Reassign location',
  SPLIT_SHIPMENT: 'Split shipment',
  OVERRIDE_PROMISE: 'Override promise',
  CONTACT_CUSTOMER: 'Contact customer',
  CONTACT_SUPPLIER: 'Contact supplier',
  ACKNOWLEDGE: 'Acknowledge',
  OTHER: 'Other',
}

const DIALOG_FOR: Partial<Record<AiActionKind, SuggestedDialog>> = {
  REASSIGN_LOCATION: 'reassign',
  SPLIT_SHIPMENT: 'release',
  OVERRIDE_PROMISE: 'override',
}

interface Props {
  order: OrderDetail
  onOpen: (kind: SuggestedDialog, line: OrderLine) => void
}

/** AI exception summary: advisory only. Generating it changes nothing; actions open the normal dialogs. */
export function AiSummaryPanel({ order, onOpen }: Props) {
  const [generate, { isLoading }] = useExceptionSummaryMutation()
  const [result, setResult] = useState<ExceptionSummaryResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  const run = async () => {
    setError(null)
    try {
      setResult(await generate(order.id).unwrap())
    } catch (err) {
      setError(parseError(err).message)
    }
  }

  const lineByNo = (n: number | null) => order.lines.find((l) => l.line_no === n && !l.deleted && l.open_qty > 0)
  const s = result?.summary

  return (
    <section className="card ai-panel" aria-label="AI exception summary">
      <div className="section-head">
        <h2>
          AI summary <Badge tone="accent">advisory</Badge>
        </h2>
        <button className="btn btn-small" onClick={run} disabled={isLoading}>
          {isLoading ? 'Thinking…' : result ? 'Regenerate' : 'Explain with AI'}
        </button>
      </div>
      {!result && !error && !isLoading && (
        <p className="muted small">
          Explains what happened, the current plan and next best actions, from this order's data. It changes nothing.
        </p>
      )}
      {error && (
        <div className="state state-error" role="alert">
          {error}
        </div>
      )}
      {s && result && (
        <div className="ai-summary">
          <p className="ai-headline">{s.headline}</p>
          {s.unverified_references.length > 0 && (
            <p className="text-warn small" role="note">
              Check these: {s.unverified_references.join(', ')} {s.unverified_references.length === 1 ? 'is' : 'are'} not in
              the order's data.
            </p>
          )}
          <div className="grid-2">
            <div>
              <h3>What happened</h3>
              <ul>{s.what_happened.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
            <div>
              <h3>Current plan</h3>
              <ul>{s.current_plan.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          </div>
          {s.next_best_actions.length > 0 && (
            <>
              <h3>Next best actions</h3>
              <ol className="ai-actions">
                {s.next_best_actions.map((a, i) => {
                  const dialog = DIALOG_FOR[a.kind]
                  const line = lineByNo(a.line_no)
                  return (
                    <li key={i}>
                      <div>
                        <Badge tone="info">{KIND_LABEL[a.kind]}</Badge> <strong>{a.action}</strong>
                        {a.line_no != null && <span className="muted"> · line {a.line_no}</span>}
                        <div className="muted small">{a.why}</div>
                      </div>
                      {dialog && line && (
                        <button className="btn btn-small" onClick={() => onOpen(dialog, line)}>
                          Open…
                        </button>
                      )}
                      {a.kind === 'EXPEDITE_RECEIPT' && (
                        <Link className="btn btn-small" to="/supply">
                          Go to supply
                        </Link>
                      )}
                    </li>
                  )
                })}
              </ol>
            </>
          )}
          <p className="muted small">
            Generated {fmtDateTime(result.generated_at)} by {result.model} ·{' '}
            <Link to={`/ai/interactions/${result.interaction_id}`}>see prompt &amp; data</Link>
          </p>
        </div>
      )}
    </section>
  )
}
