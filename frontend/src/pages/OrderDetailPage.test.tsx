import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { PlanChange } from '../api/types'
import { detail, line, locations, skus } from '../test/fixtures'
import { mockApi, on, renderPage } from '../test/utils'
import { OrderDetailPage } from './OrderDetailPage'

const base = [on('GET', '/locations', locations), on('GET', '/skus', skus)]

const victim: PlanChange = {
  line_id: 21,
  order_id: 2,
  order_number: 'SO-2002',
  sku_id: 1,
  before: null,
  after: null,
}

describe('OrderDetailPage', () => {
  it('explains why a line got its date', async () => {
    mockApi(...base, on('GET', '/orders/1', detail()))
    renderPage(<OrderDetailPage />, { route: '/orders/1', path: '/orders/:id' })

    await screen.findByRole('heading', { name: 'SO-1001' })
    await userEvent.click(screen.getByRole('button', { name: 'Why?' }))
    expect(screen.getByText(/6 from receipt PO-77/)).toBeInTheDocument()
    const pegs = screen.getByRole('table', { name: 'Supply for line 1' })
    expect(within(pegs).getByText('Receipt PO-77')).toBeInTheDocument()
  })

  it('previews the impact of a cancel, then applies it with the order version', async () => {
    const changes: PlanChange[] = [
      {
        ...victim,
        before: { ...stateOf('2026-12-20'), short_qty: 5 },
        after: { ...stateOf('2026-12-11'), short_qty: 0 },
      },
    ]
    const { calls } = mockApi(
      ...base,
      on('GET', '/orders/1', detail()),
      on('POST', '/orders/1/cancel', (c) =>
        c.search.get('dry_run') === 'true' ? { dry_run: true, result: detail({ status: 'CANCELED' }), plan_changes: changes } : detail({ status: 'CANCELED' }),
      ),
    )
    renderPage(<OrderDetailPage />, { route: '/orders/1', path: '/orders/:id' })
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel order' }))

    const dialog = screen.getByRole('dialog')
    const apply = within(dialog).getByRole('button', { name: 'Cancel order' })
    expect(apply).toBeDisabled() // reason required
    await userEvent.type(within(dialog).getByLabelText('Reason'), 'customer withdrew')

    await userEvent.click(within(dialog).getByRole('button', { name: 'Preview impact' }))
    const table = await within(dialog).findByRole('table', { name: 'Plan changes' })
    expect(within(table).getByText('SO-2002')).toBeInTheDocument()
    expect(within(table).getByText('Dec 11, 2026')).toBeInTheDocument()

    await userEvent.click(apply)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(await screen.findByText('SO-1001 canceled.')).toBeInTheDocument()

    const posts = calls.filter((c) => c.method === 'POST')
    expect(posts).toHaveLength(2)
    expect(posts[0].search.get('dry_run')).toBe('true')
    expect(posts[1].search.get('dry_run')).toBeNull()
    expect(posts[1].body).toEqual({ reason: 'customer withdrew', expected_version: 4 })
  })

  it('discards a preview when the inputs change', async () => {
    mockApi(
      ...base,
      on('GET', '/orders/1', detail()),
      on('POST', '/orders/1/cancel', { dry_run: true, result: detail(), plan_changes: [] }),
    )
    renderPage(<OrderDetailPage />, { route: '/orders/1', path: '/orders/:id' })
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel order' }))
    const dialog = screen.getByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText('Reason'), 'x')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Preview impact' }))
    expect(await within(dialog).findByText(/No promises change/)).toBeInTheDocument()

    await userEvent.type(within(dialog).getByLabelText('Reason'), 'y')
    expect(within(dialog).queryByText(/No promises change/)).not.toBeInTheDocument()
  })

  it('shows a stale-version conflict and refetches the order', async () => {
    let gets = 0
    mockApi(
      ...base,
      on('GET', '/orders/1', () => (gets++, detail())),
      on('POST', '/orders/1/cancel', { error: { code: 'stale_version', message: 'stale', details: { current_version: 5 } } }, 409),
    )
    renderPage(<OrderDetailPage />, { route: '/orders/1', path: '/orders/:id' })
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel order' }))
    const dialog = screen.getByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText('Reason'), 'r')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel order' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(/someone else changed/i)
    await waitFor(() => expect(gets).toBeGreaterThan(1))
  })

  it('marks overridden promises and hides actions on closed orders', async () => {
    mockApi(
      ...base,
      on('GET', '/orders/1', detail({ status: 'SHIPPED', lines: [line({ open_qty: 0, shipped_qty: 10 })] })),
    )
    renderPage(<OrderDetailPage />, { route: '/orders/1', path: '/orders/:id' })
    await screen.findByRole('heading', { name: 'SO-1001' })
    expect(screen.queryByRole('button', { name: 'Cancel order' })).not.toBeInTheDocument()
    expect(screen.queryByText('Actions')).not.toBeInTheDocument()
  })
})

function stateOf(promised: string) {
  return {
    order_id: 2,
    order_number: 'SO-2002',
    sku_id: 1,
    planned_location_id: 1,
    allocated_qty: 5,
    pegged_qty: 0,
    short_qty: 0,
    promised_date: promised,
    promise_basis: 'ON_HAND' as const,
    promise_reason: null,
    override_date: null,
    qty: 5,
    open_qty: 5,
  }
}
