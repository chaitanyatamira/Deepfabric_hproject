import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { Provider } from 'react-redux'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { vi } from 'vitest'
import { makeStore } from '../app/store'
import { Toaster } from '../components/Toaster'

export interface Call {
  method: string
  path: string
  search: URLSearchParams
  body: unknown
  headers: Headers
}

type Handler = (c: Call) => { status?: number; body?: unknown } | undefined

/** Stubs global fetch. Handlers are tried in order; the first to return a response wins. Unmatched calls → 404. */
export function mockApi(...handlers: Handler[]) {
  const calls: Call[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = input instanceof Request ? input : new Request(String(input), init)
    const url = new URL(req.url)
    const text = req.method === 'GET' ? '' : await req.clone().text()
    const call: Call = {
      method: req.method,
      path: url.pathname.replace(/^\/api\/v1/, ''),
      search: url.searchParams,
      body: text ? JSON.parse(text) : undefined,
      headers: req.headers,
    }
    calls.push(call)
    for (const h of handlers) {
      const r = h(call)
      if (r) {
        return new Response(r.body === undefined ? null : JSON.stringify(r.body), {
          status: r.status ?? 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
    }
    return new Response(JSON.stringify({ error: { code: 'not_found', message: `no mock for ${call.method} ${call.path}` } }), {
      status: 404,
      headers: { 'Content-Type': 'application/json' },
    })
  })
  vi.stubGlobal('fetch', fetchMock)
  return { calls, fetchMock }
}

export const on =
  (method: string, path: string | RegExp, body: ((c: Call) => unknown) | object, status = 200): Handler =>
  (c) => {
    if (c.method !== method) return undefined
    if (typeof path === 'string' ? c.path !== path : !path.test(c.path)) return undefined
    return { status, body: typeof body === 'function' ? (body as (c: Call) => unknown)(c) : body }
  }

export function renderPage(ui: ReactElement, { route = '/', path = '*' }: { route?: string; path?: string } = {}) {
  const store = makeStore({ auth: { token: 'test-token' } })
  const utils = render(
    <Provider store={store}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path={path} element={ui} />
        </Routes>
        <Toaster />
      </MemoryRouter>
    </Provider>,
  )
  return { store, ...utils }
}
