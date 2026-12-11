import { daysBetween, fmtDate, relDays } from './format'

describe('date formatting', () => {
  it('formats API dates without timezone shift', () => {
    // new Date('2026-12-01') would be Nov 30 in any zone west of UTC.
    expect(fmtDate('2026-12-01')).toBe('Dec 1, 2026')
    expect(fmtDate(null)).toBe('—')
  })

  it('counts calendar days across month and DST boundaries', () => {
    expect(daysBetween('2026-12-10', '2026-12-15')).toBe(5)
    expect(daysBetween('2026-03-07', '2026-03-09')).toBe(2)
    expect(daysBetween('2026-12-31', '2027-01-01')).toBe(1)
  })

  it('describes relative days', () => {
    expect(relDays('2026-12-10', '2026-12-10')).toBe('today')
    expect(relDays('2026-12-13', '2026-12-10')).toBe('in 3d')
    expect(relDays('2026-12-08', '2026-12-10')).toBe('2d ago')
  })
})
