import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { locations, page, skus, summary } from '../test/fixtures'
import { mockApi, on, renderPage } from '../test/utils'
import { OrdersPage } from './OrdersPage'

const base = [on('GET', '/locations', locations), on('GET', '/skus', skus), on('GET', '/exceptions', page([]))]

describe('OrdersPage', () => {
  it('lists orders with promise, risk and exception chips', async () => {
    const { calls } = mockApi(...base, on('GET', '/orders', page([summary()])))
    renderPage(<OrdersPage />, { route: '/orders' })

    expect(await screen.findByText('SO-1001')).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Orders' })
    const row = within(table).getAllByRole('row')[1]
    expect(within(row).getByText('Acme')).toBeInTheDocument()
    const promised = within(row).getByText(/Dec 15, 2026/).closest('td')!
    expect(promised).toHaveClass('text-bad') // promised after the requested date
    expect(within(row).getByText('Late vs requested')).toBeInTheDocument()
    expect(within(row).getByLabelText('risk 75')).toBeInTheDocument()

    const first = calls.find((c) => c.path === '/orders')!
    expect(first.search.get('sort')).toBe('-risk')
    expect(first.headers.get('Authorization')).toBe('Bearer test-token')
  })

  it('sends filters to the API and shows a filtered empty state', async () => {
    const { calls } = mockApi(
      ...base,
      on('GET', '/orders', (c) => page(c.search.getAll('priority').includes('LOW') ? [] : [summary()])),
    )
    renderPage(<OrdersPage />, { route: '/orders' })
    await screen.findByText('SO-1001')

    await userEvent.click(screen.getByRole('button', { name: 'LOW' }))

    expect(await screen.findByText('No orders match these filters.')).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/orders' && c.search.getAll('priority').includes('LOW'))).toBe(true)
  })

  it('shows an empty state when there are no orders', async () => {
    mockApi(...base, on('GET', '/orders', page([])))
    renderPage(<OrdersPage />, { route: '/orders' })
    expect(await screen.findByText(/No orders yet/)).toBeInTheDocument()
  })

  it('shows an error with retry', async () => {
    let fail = true
    mockApi(...base, (c) =>
      c.path !== '/orders'
        ? undefined
        : fail
          ? { status: 503, body: { error: { code: 'busy_retry_later', message: 'busy' } } }
          : { body: page([summary()]) },
    )
    renderPage(<OrdersPage />, { route: '/orders' })
    expect(await screen.findByRole('alert')).toHaveTextContent(/busy/i)
    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
  })
})
