import { parseError } from './errors'

describe('parseError', () => {
  it('reads the API error envelope and flags stale versions', () => {
    const e = parseError({ status: 409, data: { error: { code: 'stale_version', message: 'x', details: { current_version: 5 } } } })
    expect(e.stale).toBe(true)
    expect(e.code).toBe('stale_version')
    expect(e.message).toMatch(/someone else changed/i)
  })

  it('flattens validation errors into field messages', () => {
    const e = parseError({
      status: 422,
      data: { error: { code: 'validation_failed', message: 'request validation failed', details: [{ loc: ['body', 'qty'], msg: 'must be > 0' }] } },
    })
    expect(e.message).toBe('qty: must be > 0')
  })

  it('passes domain messages through', () => {
    const e = parseError({ status: 409, data: { error: { code: 'conflict', message: 'order is already shipped' } } })
    expect(e.message).toBe('order is already shipped')
    expect(e.stale).toBe(false)
  })

  it('explains network failures', () => {
    expect(parseError({ status: 'FETCH_ERROR', error: 'TypeError' }).message).toMatch(/cannot reach/i)
  })
})
