import { NavLink, Outlet } from 'react-router-dom'
import { useExceptionsQuery } from '../api/api'
import { useAppDispatch } from '../app/hooks'
import { signedOut } from '../features/auth/authSlice'
import { Toaster } from './Toaster'

export function Layout() {
  const dispatch = useAppDispatch()
  const { data: openEx } = useExceptionsQuery({ status: 'OPEN', limit: 1 }, { pollingInterval: 60_000 })
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Control Tower</div>
        <nav>
          <NavLink to="/orders">Orders</NavLink>
          <NavLink to="/exceptions">
            Exceptions {openEx && openEx.total > 0 && <span className="count">{openEx.total}</span>}
          </NavLink>
          <NavLink to="/supply">Supply</NavLink>
          <NavLink to="/skus">SKUs &amp; ATP</NavLink>
          <NavLink to="/locations">Locations</NavLink>
          <NavLink to="/audit">Audit log</NavLink>
          <NavLink to="/ai">AI assistant</NavLink>
        </nav>
        <button className="btn btn-small signout" onClick={() => dispatch(signedOut())}>
          Sign out
        </button>
      </aside>
      <main className="content">
        <Outlet />
      </main>
      <Toaster />
    </div>
  )
}
