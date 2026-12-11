/** Date helpers. API dates are 'YYYY-MM-DD' (location-local calendar days); never pass them through Date parsing
 *  with a timezone, or they shift by a day west of UTC. */

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

export function parseDay(iso: string): { y: number; m: number; d: number } {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  return { y, m, d }
}

/** '2026-12-14' -> 'Dec 14, 2026' */
export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  const { y, m, d } = parseDay(iso)
  return `${MONTHS[m - 1]} ${d}, ${y}`
}

/** Whole days from `fromIso` to `toIso` (calendar days, timezone-free). */
export function daysBetween(fromIso: string, toIso: string): number {
  const a = parseDay(fromIso)
  const b = parseDay(toIso)
  return Math.round((Date.UTC(b.y, b.m - 1, b.d) - Date.UTC(a.y, a.m - 1, a.d)) / 86_400_000)
}

export function todayIso(now: Date = new Date()): string {
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

/** 'today', 'in 3d', '2d ago' */
export function relDays(iso: string | null | undefined, today: string = todayIso()): string {
  if (!iso) return ''
  const n = daysBetween(today, iso)
  if (n === 0) return 'today'
  return n > 0 ? `in ${n}d` : `${-n}d ago`
}

/** Full timestamps are shown in the viewer's local time. */
export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return iso
  return dt.toLocaleString(undefined, { month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}

/** `<input type="datetime-local">` value -> ISO with the browser's offset (the API requires an aware datetime). */
export function localInputToIso(v: string): string {
  const dt = new Date(v)
  return dt.toISOString()
}

/** ISO datetime -> `<input type="datetime-local">` value in the browser's zone. */
export function isoToLocalInput(iso: string): string {
  const dt = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
