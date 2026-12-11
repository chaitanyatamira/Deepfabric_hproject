import { screen, within } from '@testing-library/react'
import { locations, page, skus, summary } from '../test/fixtures'
import { mockApi, on, renderPage } from '../test/utils'
import { LocationDetailPage } from './LocationsPage'

const receipt = {
  id: 7,
  receipt_number: 'PO-77',
  sku_id: 1,
  location_id: 2,
  quantity: 40,
  status: 'IN_TRANSIT',
  expected_arrival_time: '2026-12-14T15:00:00Z',
  is_delayed: true,
}

describe('LocationDetailPage', () => {
  it('shows stock, inbound and the open orders planned at the location', async () => {
    const { calls } = mockApi(
      on('GET', '/locations', locations),
      on('GET', '/skus', skus),
      on('GET', '/locations/2', locations[1]),
      on('GET', '/inventory', [{ sku_id: 1, location_id: 2, on_hand: 12, hard_reserved: 2, free_on_hand: 10, version: 1 }]),
      on('GET', '/receipts', page([receipt])),
      on('GET', '/orders', page([summary({ order_number: 'SO-2002', customer_name: 'Globex' })])),
    )
    renderPage(<LocationDetailPage />, { route: '/locations/2', path: '/locations/:id' })

    expect(await screen.findByRole('heading', { name: /TX\s+Texas DC/ })).toBeInTheDocument()
    expect(screen.getByText(/1 handling day added/)).toBeInTheDocument()

    const stock = await screen.findByRole('table', { name: 'On hand by SKU' })
    expect(within(within(stock).getAllByRole('row')[1]).getAllByRole('cell').map((c) => c.textContent)).toEqual(['SKU-A', '12', '2', '10'])

    const inbound = screen.getByRole('table', { name: 'Inbound receipts' })
    expect(within(inbound).getByText('PO-77')).toBeInTheDocument()
    expect(within(inbound).getByText('delayed')).toBeInTheDocument()

    const orders = screen.getByRole('table', { name: 'Open orders planned here' })
    expect(within(orders).getByRole('link', { name: 'SO-2002' })).toHaveAttribute('href', '/orders/1')

    const ordersCall = calls.find((c) => c.path === '/orders')!
    expect(ordersCall.search.get('location_id')).toBe('2')
    expect(ordersCall.search.getAll('status')).toEqual(['CONFIRMED', 'FULFILLING'])
    expect(calls.find((c) => c.path === '/inventory')!.search.get('location_id')).toBe('2')
    expect(calls.find((c) => c.path === '/receipts')!.search.get('location_id')).toBe('2')
  })

  it('shows empty states for a location with nothing at it', async () => {
    mockApi(
      on('GET', '/locations', locations),
      on('GET', '/skus', skus),
      on('GET', '/locations/1', locations[0]),
      on('GET', '/inventory', []),
      on('GET', '/receipts', page([])),
      on('GET', '/orders', page([])),
    )
    renderPage(<LocationDetailPage />, { route: '/locations/1', path: '/locations/:id' })
    expect(await screen.findByText('No stock here.')).toBeInTheDocument()
    expect(screen.getByText('Nothing inbound.')).toBeInTheDocument()
    expect(screen.getByText('No open orders are planned to ship from here.')).toBeInTheDocument()
  })
})
