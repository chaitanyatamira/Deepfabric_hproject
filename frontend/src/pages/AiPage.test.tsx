import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { AiInteraction, NoteProposal, PlanChange, ProposedAction } from '../api/types'
import { detail, locations, skus } from '../test/fixtures'
import { mockApi, on, renderPage } from '../test/utils'
import { AiPage } from './AiPage'
import { OrderDetailPage } from './OrderDetailPage'

const change: PlanChange = {
  line_id: 11,
  order_id: 1,
  order_number: 'SO-1001',
  sku_id: 1,
  before: null,
  after: null,
}

const action = (p: Partial<ProposedAction>): ProposedAction => ({
  id: 'a1',
  type: 'DELAY_RECEIPT',
  label: 'Delay PO-77 to 2026-12-20 (was 2026-12-14)',
  confidence: 0.95,
  source_quote: 'PO-77 is a week late',
  reason: 'supplier email',
  applicable: true,
  problem: null,
  selected: true,
  params: {},
  ...p,
})

const proposal: NoteProposal = {
  summary: 'PO-77 slips a week.',
  references: [
    { text: 'PO-77', entity_type: 'RECEIPT', matched: 'PO-77', confidence: 0.98, reason: 'exact', low_confidence: false },
    { text: 'SO-9', entity_type: 'ORDER', matched: null, confidence: 0, reason: 'SO-9 is not an open order', low_confidence: false },
  ],
  actions: [
    action({}),
    action({ id: 'a2', type: 'REASSIGN_LINE', label: 'Ship SO-1001 line 1 from TX-01', confidence: 0.55, selected: false }),
    action({ id: 'a3', type: 'OVERRIDE_PROMISE', label: 'Promise SO-9 line 1', applicable: false, selected: false, problem: 'order SO-9 not found' }),
  ],
  questions: ['Is the new date confirmed?'],
  unverified_references: [],
  preview: { results: [{ id: 'a1', ok: true, error: null }], plan_changes: [change], all_ok: true },
}

const interaction: AiInteraction = {
  id: 7,
  feature: 'NOTE_TO_ACTIONS',
  status: 'GENERATED',
  order_id: null,
  order_number: null,
  user: 'Planner',
  model: 'claude-opus-5-5',
  prompt_version: 'note-v1',
  input_text: 'PO-77 is a week late',
  error_message: null,
  input_tokens: 1,
  output_tokens: 1,
  latency_ms: 1,
  decided_at: null,
  created_at: '2026-12-10T15:00:00Z',
  decided_by: null,
  prompt_text: '...',
  context: {},
  response_text: '{}',
  proposal,
  entity_versions: { 'receipt:1': 1 },
  apply_result: null,
}

const emptyLog = on('GET', '/ai/interactions', { items: [], total: 0, limit: 20, offset: 0 })

describe('AiPage', () => {
  it('shows matches and confidence, pre-selects only confident actions, and applies what the planner ticks', async () => {
    const { calls } = mockApi(
      emptyLog,
      on('POST', '/ai/notes/interpret', interaction, 201),
      on('POST', '/ai/interactions/7/preview', { results: [], plan_changes: [change], all_ok: true }),
      on('POST', '/ai/interactions/7/apply', {
        applied_action_ids: ['a1', 'a2'],
        results: [{ id: 'a1', label: 'Delay PO-77' }, { id: 'a2', label: 'Ship SO-1001 from TX-01' }],
        plan_changes: [],
        already_applied: false,
      }),
    )
    renderPage(<AiPage />)

    await userEvent.type(screen.getByLabelText('Note'), 'PO-77 is a week late')
    await userEvent.click(screen.getByRole('button', { name: 'Propose updates' }))
    const card = await screen.findByRole('region', { name: 'AI proposal' })

    const refs = within(card).getByRole('table', { name: 'References' })
    expect(within(refs).getByText('no match')).toBeInTheDocument()
    expect(within(refs).getByText('98%')).toBeInTheDocument()

    const a1 = within(card).getByRole('checkbox', { name: /Delay PO-77/ })
    const a2 = within(card).getByRole('checkbox', { name: /Ship SO-1001/ })
    const a3 = within(card).getByRole('checkbox', { name: /Promise SO-9/ })
    expect(a1).toBeChecked()
    expect(a2).not.toBeChecked() // EC-AI03
    expect(within(card).getByText(/low confidence: not pre-selected/)).toBeInTheDocument()
    expect(a3).toBeDisabled() // EC-AI02
    expect(within(card).getByText(/Cannot apply: order SO-9 not found/)).toBeInTheDocument()

    // The stored preview is shown for the pre-selected set; changing the selection asks for a new one.
    expect(within(card).getByRole('table', { name: 'Plan changes' })).toBeInTheDocument()
    await userEvent.click(a2)
    const apply = within(card).getByRole('button', { name: 'Apply 2 selected' })
    expect(apply).toBeDisabled()
    await userEvent.click(within(card).getByRole('button', { name: 'Preview impact' }))
    await waitFor(() => expect(apply).toBeEnabled())
    expect(calls.find((c) => c.path === '/ai/interactions/7/preview')?.body).toEqual({ action_ids: ['a1', 'a2'] })

    await userEvent.click(apply)
    expect(await within(card).findByText('Applied')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/ai/interactions/7/apply')?.body).toEqual({ action_ids: ['a1', 'a2'] })
  })

  it('reports a stale proposal without applying anything', async () => {
    mockApi(
      emptyLog,
      on('POST', '/ai/notes/interpret', interaction, 201),
      on(
        'POST',
        '/ai/interactions/7/apply',
        { error: { code: 'proposal_stale', message: 'PO-77 changed after this proposal was made; generate it again' } },
        409,
      ),
    )
    renderPage(<AiPage />)
    await userEvent.type(screen.getByLabelText('Note'), 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Propose updates' }))
    const card = await screen.findByRole('region', { name: 'AI proposal' })
    await userEvent.click(within(card).getByRole('button', { name: 'Apply 1 selected' }))
    expect(await within(card).findByRole('alert')).toHaveTextContent('generate it again Nothing was applied.')
  })

  it('explains when AI is unavailable', async () => {
    mockApi(
      emptyLog,
      on('POST', '/ai/notes/interpret', { error: { code: 'ai_unavailable', message: 'AI is not configured.' } }, 503),
    )
    renderPage(<AiPage />)
    await userEvent.type(screen.getByLabelText('Note'), 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Propose updates' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Everything else keeps working')
  })
})

describe('AI summary on the order page', () => {
  it('is advisory, flags unverified references and opens the normal dialog for a suggestion', async () => {
    mockApi(
      on('GET', '/locations', locations),
      on('GET', '/skus', skus),
      on('GET', '/orders/1', detail()),
      on('POST', '/ai/orders/1/exception-summary', {
        interaction_id: 3,
        order_id: 1,
        order_number: 'SO-1001',
        model: 'claude-opus-5-5',
        generated_at: '2026-12-10T15:00:00Z',
        summary: {
          headline: 'SO-1001 waits on PO-77.',
          what_happened: ['PO-77 moved out a week.'],
          current_plan: ['Line 1: 4 on hand, 6 on PO-77.'],
          next_best_actions: [{ action: 'Reassign to TX-01', why: 'TX has stock', kind: 'REASSIGN_LOCATION', line_no: 1 }],
          unverified_references: ['PO-99'],
        },
      }),
    )
    renderPage(<OrderDetailPage />, { route: '/orders/1', path: '/orders/:id' })
    const panel = await screen.findByRole('region', { name: 'AI exception summary' })
    await userEvent.click(within(panel).getByRole('button', { name: 'Explain with AI' }))

    expect(await within(panel).findByText('SO-1001 waits on PO-77.')).toBeInTheDocument()
    expect(within(panel).getByRole('note')).toHaveTextContent('PO-99')
    await userEvent.click(within(panel).getByRole('button', { name: 'Open…' }))
    expect(screen.getByRole('dialog')).toHaveTextContent(/Reassign/)
  })
})
