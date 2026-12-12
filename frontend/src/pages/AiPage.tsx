import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  useAiInteractionQuery,
  useAiInteractionsQuery,
  useApplyProposalMutation,
  useInterpretNoteMutation,
  usePreviewProposalMutation,
  useRejectProposalMutation,
} from '../api/api'
import type { ActionPreview, AiInteraction, AiStatus, ApplyResult, NoteProposal } from '../api/types'
import { DataState } from '../components/DataState'
import { Pagination } from '../components/Pagination'
import { PlanChanges } from '../components/PlanChanges'
import { Badge, Breadcrumbs, KpiStrip, PageHeader, SectionHeader, TablePanel, type Kpi } from '../components/ui'
import { parseError } from '../lib/errors'
import { fmtDateTime } from '../lib/format'
import { useToast } from '../lib/hooks'

const EXAMPLE =
  'Supplier emailed: PO-BRK-1002 to Chennai is running about a week late. For SO-1003, ship whatever we have on hand now and the rest when it lands.'

const STATUS_TONE: Record<AiStatus, string> = { GENERATED: 'info', APPLIED: 'good', REJECTED: 'muted', FAILED: 'bad' }
const STATUS_TEXT: Record<AiStatus, string> = { GENERATED: 'Proposed', APPLIED: 'Applied', REJECTED: 'Discarded', FAILED: 'Failed' }
const pct = (c: number) => `${Math.round(c * 100)}%`

/** Note → proposed actions. Nothing changes until the planner ticks actions and presses Apply. */
export function AiPage() {
  const [text, setText] = useState('')
  const aiKpis = useAiKpis()
  const [interpret, { isLoading }] = useInterpretNoteMutation()
  const [proposal, setProposal] = useState<AiInteraction | null>(null)
  const [error, setError] = useState<string | null>(null)

  const submit = async () => {
    setError(null)
    try {
      setProposal(await interpret({ text: text.trim() }).unwrap())
    } catch (err) {
      setError(parseError(err).message)
    }
  }

  return (
    <div className="page">
      <PageHeader
        title="AI planner notes"
        description="Paste a supplier email or planner note. The assistant proposes updates with the records it matched; you review the impact and choose what to apply. Nothing changes until you apply, and every step is logged."
      />
      <KpiStrip label="AI activity summary" items={aiKpis} />
      <section className="panel panel-pad note-box" aria-label="Planner note">
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault()
            if (text.trim() && !isLoading) submit()
          }}
        >
          <label className="field">
            <span className="field-label">Note</span>
            <textarea rows={4} value={text} maxLength={4000} onChange={(e) => setText(e.target.value)} placeholder={EXAMPLE} />
          </label>
          <div className="actions">
            <button type="submit" className="btn btn-primary" disabled={!text.trim() || isLoading}>
              {isLoading ? 'Reading the note…' : 'Propose updates'}
            </button>
            {!text && (
              <button type="button" className="btn" onClick={() => setText(EXAMPLE)}>
                Use example
              </button>
            )}
          </div>
        </form>
        {error && (
          <div className="alert alert-error" role="alert">
            <span className="alert-icon" aria-hidden="true">!</span>
            <div className="alert-text">{error}</div>
          </div>
        )}
      </section>
      {proposal && <ProposalCard key={proposal.id} interaction={proposal} onDone={() => setProposal(null)} />}
      <AiLog />
    </div>
  )
}

function ProposalCard({ interaction, onDone }: { interaction: AiInteraction; onDone: () => void }) {
  const toast = useToast()
  const p = interaction.proposal as NoteProposal
  const [selected, setSelected] = useState<Set<string>>(() => new Set(p.actions.filter((a) => a.selected).map((a) => a.id)))
  const [preview, setPreview] = useState<ActionPreview | null>(p.preview)
  const [applied, setApplied] = useState<ApplyResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [runPreview, previewState] = usePreviewProposalMutation()
  const [runApply, applyState] = useApplyProposalMutation()
  const [runReject, rejectState] = useRejectProposalMutation()
  const busy = previewState.isLoading || applyState.isLoading || rejectState.isLoading
  const ids = useMemo(() => p.actions.filter((a) => selected.has(a.id)).map((a) => a.id), [p.actions, selected])

  // The stored preview covers the pre-selected actions; any change of selection needs a fresh one.
  const initial = useMemo(() => p.actions.filter((a) => a.selected).map((a) => a.id).join(','), [p.actions])
  useEffect(() => {
    setPreview(ids.join(',') === initial ? p.preview : null)
  }, [ids, initial, p.preview])

  const toggle = (id: string) =>
    setSelected((s) => {
      const next = new Set(s)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  const guard = async (work: () => Promise<void>) => {
    setError(null)
    try {
      await work()
    } catch (err) {
      setError(parseError(err).message)
    }
  }
  const doPreview = () => guard(async () => setPreview(await runPreview({ id: interaction.id, action_ids: ids }).unwrap()))
  const doApply = () =>
    guard(async () => {
      const r = await runApply({ id: interaction.id, action_ids: ids }).unwrap()
      setApplied(r)
      toast('success', r.already_applied ? 'This proposal was already applied.' : `Applied ${r.results.length} update(s).`)
    })
  const doReject = () =>
    guard(async () => {
      await runReject(interaction.id).unwrap()
      toast('success', 'Proposal discarded.')
      onDone()
    })

  const resultFor = (id: string) => preview?.results.find((r) => r.id === id)
  const canApply = ids.length > 0 && !!preview && preview.all_ok && !busy && !applied

  return (
    <section className="panel panel-pad note-box" aria-label="AI proposal">
      <div className="section-head">
        <h2>
          Proposal {!applied && <span className="advisory">Not applied yet</span>}
        </h2>
        <Link to={`/ai/interactions/${interaction.id}`} className="small">
          Prompt &amp; data #{interaction.id}
        </Link>
      </div>
      <p>{p.summary}</p>
      {p.unverified_references.length > 0 && (
        <div className="alert alert-warn" role="note">
          The AI mentioned {p.unverified_references.join(', ')}, which {p.unverified_references.length === 1 ? 'is' : 'are'} not in
          the system.
        </div>
      )}

      {p.references.length > 0 && (
        <>
          <h3>What the note refers to</h3>
          <div className="table-wrap">
          <table className="table table-compact table-plain" aria-label="References">
            <thead>
              <tr>
                <th>In the note</th>
                <th>Matched</th>
                <th>Confidence</th>
                <th>Why</th>
              </tr>
            </thead>
            <tbody>
              {p.references.map((r, i) => (
                <tr key={i}>
                  <td>“{r.text}”</td>
                  <td>{r.matched ? <span className="mono strong">{r.matched}</span> : <Badge tone="bad">no match</Badge>}</td>
                  <td className="num">
                    {r.matched ? (
                      <>
                        <span className={`confidence ${r.low_confidence ? 'low' : ''}`}>{pct(r.confidence)}</span>
                        {r.low_confidence && <span className="text-warn small"> low</span>}
                      </>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td className="muted">{r.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </>
      )}

      <h3>Proposed updates</h3>
      {p.actions.length === 0 ? (
        <p className="empty empty-inline">The note does not ask for any update the system can make.</p>
      ) : (
        <ul className="ai-proposed">
          {p.actions.map((a) => {
            const r = resultFor(a.id)
            return (
              <li key={a.id} className={a.applicable ? '' : 'disabled'}>
                <label className="check">
                  <input
                    type="checkbox"
                    aria-label={a.label}
                    checked={selected.has(a.id)}
                    disabled={!a.applicable || !!applied || busy}
                    onChange={() => toggle(a.id)}
                  />
                  <span>
                    <strong>{a.label}</strong>
                    <span className={`confidence ${a.confidence < 0.7 ? 'low' : ''}`} title="Model confidence">
                      {pct(a.confidence)} confidence
                    </span>
                    {a.confidence < 0.7 && a.applicable && <span className="text-warn small"> · low confidence: not pre-selected</span>}
                    <div className="detail">
                      Reason: {a.reason}
                      {a.source_quote && <> · from “{a.source_quote}”</>}
                    </div>
                    {a.problem && <div className="text-bad small">Cannot apply: {a.problem}</div>}
                    {r && !r.ok && r.error && <div className="text-bad small">Preview failed: {r.error.message}</div>}
                  </span>
                </label>
              </li>
            )
          })}
        </ul>
      )}

      {p.questions.length > 0 && (
        <>
          <h3>Worth checking</h3>
          <ul className="small">{p.questions.map((q, i) => <li key={i}>{q}</li>)}</ul>
        </>
      )}

      {error && (
        <div className="alert alert-error" role="alert">
          <span className="alert-icon" aria-hidden="true">!</span>
          <div className="alert-text">{error}</div>
        </div>
      )}

      {applied ? (
        <section className="preview">
          <h3>Applied</h3>
          <ul>{applied.results.map((r) => <li key={r.id}>{r.label}</li>)}</ul>
          <PlanChanges changes={applied.plan_changes} />
          <div className="actions">
            <button className="btn" onClick={onDone}>
              Done
            </button>
          </div>
        </section>
      ) : (
        <>
          {preview && ids.length > 0 && (
            <section className="preview">
              <h3>Impact preview</h3>
              <PlanChanges changes={preview.plan_changes} />
            </section>
          )}
          <div className="actions proposal-actions">
            <button className="btn btn-ghost" onClick={doReject} disabled={busy}>
              Discard
            </button>
            <span className="spacer" />
            {!preview && ids.length > 0 && <span className="muted small">Preview the impact before applying.</span>}
            <button className="btn" onClick={doPreview} disabled={!ids.length || busy}>
              {previewState.isLoading ? 'Previewing…' : 'Preview impact'}
            </button>
            <button className="btn btn-primary" onClick={doApply} disabled={!canApply} title={preview ? '' : 'Preview first'}>
              {applyState.isLoading ? 'Applying…' : `Apply ${ids.length} selected`}
            </button>
          </div>
        </>
      )}
    </section>
  )
}

function AiLog() {
  const [offset, setOffset] = useState(0)
  const { data, isLoading, error, refetch } = useAiInteractionsQuery({ limit: 20, offset })
  return (
    <TablePanel label="AI activity" title="AI activity" count={data ? `${data.total} ${data.total === 1 ? 'call' : 'calls'}` : undefined}>
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.items.length === 0} empty="No AI calls yet.">
        <div className="table-wrap scroll">
        <table className="table table-compact" aria-label="AI activity">
          <thead>
            <tr>
              <th>When</th>
              <th>Feature</th>
              <th>Order</th>
              <th>Input</th>
              <th>Status</th>
              <th>Model</th>
            </tr>
          </thead>
          <tbody>
            {data?.items.map((r) => (
              <tr key={r.id}>
                <td className="nowrap">
                  <Link to={`/ai/interactions/${r.id}`}>{fmtDateTime(r.created_at)}</Link>
                </td>
                <td className="nowrap">{r.feature === 'NOTE_TO_ACTIONS' ? 'Note → updates' : 'Exception summary'}</td>
                <td className="mono">{r.order_id ? <Link to={`/orders/${r.order_id}`}>{r.order_number ?? `#${r.order_id}`}</Link> : '—'}</td>
                <td className="muted ellipsis">{r.input_text ?? ''}</td>
                <td>
                  <Badge tone={STATUS_TONE[r.status]}>{STATUS_TEXT[r.status]}</Badge>
                </td>
                <td className="muted small">
                  <span className="ellipsis model-id" title={r.model ?? undefined}>
                    {r.model}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
        {data && (
          <div className="panel-foot">
            <Pagination total={data.total} limit={20} offset={offset} noun="call" onChange={setOffset} />
          </div>
        )}
      </DataState>
    </TablePanel>
  )
}

/** Everything stored for one call: what the model saw, what it answered, and what the planner decided. */
export function AiInteractionPage() {
  const id = Number(useParams().id)
  const { data: r, isLoading, error, refetch } = useAiInteractionQuery(id)
  return (
    <div className="page">
      <Breadcrumbs items={[{ label: 'AI planner notes', to: '/ai' }, { label: `Interaction #${id}` }]} />
      <DataState isLoading={isLoading} error={error} onRetry={refetch}>
        {r && (
          <>
            <header className="page-header">
              <div className="order-title">
                <h1>AI interaction #{r.id}</h1>
                <Badge tone={STATUS_TONE[r.status]}>{STATUS_TEXT[r.status]}</Badge>
              </div>
            </header>
            <section className="section">
              <dl className="facts">
                <div>
                  <dt>Feature</dt>
                  <dd>{r.feature}</dd>
                </div>
                <div>
                  <dt>When</dt>
                  <dd>{fmtDateTime(r.created_at)}</dd>
                </div>
                <div>
                  <dt>User</dt>
                  <dd>{r.user ?? '—'}</dd>
                </div>
                <div>
                  <dt>Model / prompt</dt>
                  <dd>
                    {r.model} · {r.prompt_version}
                  </dd>
                </div>
                <div>
                  <dt>Tokens in / out</dt>
                  <dd>
                    {r.input_tokens ?? '—'} / {r.output_tokens ?? '—'} · {r.latency_ms ?? '—'} ms
                  </dd>
                </div>
                {r.order_id && (
                  <div>
                    <dt>Order</dt>
                    <dd>
                      <Link to={`/orders/${r.order_id}`}>{r.order_number ?? `#${r.order_id}`}</Link>
                    </dd>
                  </div>
                )}
                {r.decided_at && (
                  <div>
                    <dt>Decision</dt>
                    <dd>
                      {r.status} by {r.decided_by} at {fmtDateTime(r.decided_at)}
                    </dd>
                  </div>
                )}
              </dl>
              {r.error_message && (
                <div className="alert alert-error" role="alert">
                  {r.error_message}
                </div>
              )}
            </section>
            {r.input_text && (
              <section className="section">
                <SectionHeader title="Note" />
                <p className="prewrap panel panel-pad">{r.input_text}</p>
              </section>
            )}
            {r.apply_result && (
              <section className="section">
                <SectionHeader title="What was applied" />
                <ul>{r.apply_result.results.map((x) => <li key={x.id}>{x.label}</li>)}</ul>
                <PlanChanges changes={r.apply_result.plan_changes} />
              </section>
            )}
            <Raw title="Validated proposal" value={r.proposal} open />
            <Raw title="Model response (raw)" value={r.response_text} />
            <Raw title="Prompt sent to the model" value={r.prompt_text} />
            <Raw title="Grounding data" value={r.context} />
            <Raw title="Entity versions at proposal time" value={r.entity_versions} />
          </>
        )}
      </DataState>
    </div>
  )
}

function Raw({ title, value, open = false }: { title: string; value: unknown; open?: boolean }) {
  if (value == null) return null
  const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2)
  return (
    <details className="disclosure" open={open}>
      <summary>{title}</summary>
      <pre className="raw">{text}</pre>
    </details>
  )
}

/** Counts by outcome, straight from list totals. Only note-to-updates calls produce proposals to decide on. */
function useAiKpis(): Kpi[] {
  const awaiting = useAiInteractionsQuery({ feature: 'NOTE_TO_ACTIONS', status: 'GENERATED', limit: 1 }).data?.total
  const applied = useAiInteractionsQuery({ feature: 'NOTE_TO_ACTIONS', status: 'APPLIED', limit: 1 }).data?.total
  const rejected = useAiInteractionsQuery({ feature: 'NOTE_TO_ACTIONS', status: 'REJECTED', limit: 1 }).data?.total
  const failed = useAiInteractionsQuery({ status: 'FAILED', limit: 1 }).data?.total
  const all = useAiInteractionsQuery({ limit: 1 }).data?.total
  return [
    { label: 'Awaiting decision', value: awaiting, tone: 'warn', sub: 'note proposals not applied or rejected' },
    { label: 'Applied', value: applied, tone: 'good', sub: 'proposals you applied' },
    { label: 'Rejected', value: rejected, tone: 'muted', sub: 'proposals you turned down' },
    { label: 'Failed', value: failed, tone: 'bad', sub: 'model or validation errors' },
    { label: 'All AI calls', value: all, sub: 'notes and exception summaries' },
  ]
}
