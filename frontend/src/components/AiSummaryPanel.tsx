import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useExceptionSummaryMutation } from '../api/api'
import type { AiActionKind, ExceptionSummaryResult, OrderDetail, OrderLine } from '../api/types'
import { parseError } from '../lib/errors'
import { fmtDateTime } from '../lib/format'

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
    <section className="ai-panel" aria-label="AI exception summary">
      <div className="ai-bar">
        <span className="ai-title">AI summary</span>
        <span className="advisory">Advisory</span>
        <span className="ai-note">
          {result
            ? `Generated ${fmtDateTime(result.generated_at)}. Suggestions open the normal dialogs; nothing changes until you confirm there.`
            : "Explains what happened, the current plan and next best actions from this order's data. It changes nothing."}
        </span>
        <button className="btn btn-sm" onClick={run} disabled={isLoading}>
          {isLoading ? 'Thinking…' : result ? 'Regenerate' : 'Explain with AI'}
        </button>
      </div>
      {error && (
        <div className="ai-body">
          <div className="alert alert-error" role="alert">
            <span className="alert-icon" aria-hidden="true">!</span>
            <div className="alert-text">{error}</div>
          </div>
        </div>
      )}
      {s && result && (
        <div className="ai-body ai-summary">
          <p className="ai-headline">{s.headline}</p>
          {s.unverified_references.length > 0 && (
            <div className="alert alert-warn" role="note">
              Check these: {s.unverified_references.join(', ')} {s.unverified_references.length === 1 ? 'is' : 'are'} not in the
              order's data.
            </div>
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
            <div>
              <h3>Suggested next steps</h3>
              <ol className="ai-actions">
                {s.next_best_actions.map((a, i) => {
                  const dialog = DIALOG_FOR[a.kind]
                  const line = lineByNo(a.line_no)
                  return (
                    <li key={i}>
                      <div>
                        <strong>{a.action}</strong>
                        <span className="muted">
                          {' '}
                          · {KIND_LABEL[a.kind]}
                          {a.line_no != null && <> · line {a.line_no}</>}
                        </span>
                        <div className="muted small">{a.why}</div>
                      </div>
                      {dialog && line && (
                        <button className="btn btn-sm" onClick={() => onOpen(dialog, line)}>
                          Open…
                        </button>
                      )}
                      {a.kind === 'EXPEDITE_RECEIPT' && (
                        <Link className="btn btn-sm" to="/supply">
                          Go to supply
                        </Link>
                      )}
                    </li>
                  )
                })}
              </ol>
            </div>
          )}
          <p className="ai-meta">
            Model {result.model} · <Link to={`/ai/interactions/${result.interaction_id}`}>see prompt &amp; data</Link>
          </p>
        </div>
      )}
    </section>
  )
}
