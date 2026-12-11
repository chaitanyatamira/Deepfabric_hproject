import { describeException } from './exceptions'

describe('describeException', () => {
  it('explains a late promise with dates and days', () => {
    expect(
      describeException({
        type: 'LATE_VS_REQUESTED',
        details: { requested_ship_date: '2026-12-12', effective_promised_date: '2026-12-15', days_late: 3 },
      }),
    ).toBe('Promised Dec 15, 2026, 3 days after the requested ship date Dec 12, 2026.')
  })

  it('lists alternative locations for backorders', () => {
    const text = describeException({
      type: 'BACKORDERED',
      details: { pegged_qty: 6, short_qty: 0, alternatives: [{ location_id: 2, code: 'TX', atp_today: 40 }] },
    })
    expect(text).toContain('Available now at TX (40)')
  })

  it('handles a slip to no date', () => {
    expect(
      describeException({ type: 'PROMISE_SLIPPED', details: { previous_promise: '2026-12-14', new_promise: null, baseline: '2026-12-12' } }),
    ).toBe('Promise moved from Dec 14, 2026 to no date (first promised Dec 12, 2026).')
  })

  it('tolerates missing details', () => {
    expect(describeException({ type: 'UNPROMISABLE', details: null })).toMatch(/0 units short/)
  })
})
