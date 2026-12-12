import { useEffect, useRef, useState, type ComponentType, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAppDispatch } from '../app/hooks'
import { signedOut } from '../features/auth/authSlice'
import { useLiveCounts } from '../lib/liveData'
import {
  IconAlert,
  IconBell,
  IconBox,
  IconChevronDown,
  IconChevronRight,
  IconHistory,
  IconLogout,
  IconMenu,
  IconNote,
  IconOrders,
  IconPin,
  IconSearch,
  IconSidebar,
  IconTruck,
} from './icons'
import { Toaster } from './Toaster'

const COLLAPSE_KEY = 'ct.sidebar.collapsed'

type Icon = ComponentType<{ size?: number }>

const NAV: { heading: string; items: { to: string; label: string; icon: Icon; badge?: 'exceptions' }[] }[] = [
  {
    heading: 'Work',
    items: [
      { to: '/orders', label: 'Orders', icon: IconOrders },
      { to: '/exceptions', label: 'Exceptions', icon: IconAlert, badge: 'exceptions' },
    ],
  },
  {
    heading: 'Supply',
    items: [
      { to: '/supply', label: 'Supply', icon: IconTruck },
      { to: '/skus', label: 'SKUs', icon: IconBox },
      { to: '/locations', label: 'Locations', icon: IconPin },
    ],
  },
  { heading: 'Records', items: [{ to: '/audit', label: 'Audit log', icon: IconHistory }] },
  { heading: 'Assistant', items: [{ to: '/ai', label: 'AI planner notes', icon: IconNote }] },
]

const fmt = (n: number | undefined) => (n == null ? '–' : String(n))

function LiveRow({ to, label, value, tone }: { to: string; label: string; value: number | undefined; tone?: 'bad' | 'warn' }) {
  return (
    <Link className="live-row" to={to}>
      <span>{label}</span>
      <span className="live-end">
        <span className={`live-value ${value ? tone ?? '' : ''}`}>{fmt(value)}</span>
        <IconChevronRight className="live-go" aria-hidden="true" />
      </span>
    </Link>
  )
}

export function Layout() {
  const live = useLiveCounts()
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === '1')
  const [drawer, setDrawer] = useState(false)
  const location = useLocation()

  useEffect(() => setDrawer(false), [location.pathname])
  useEffect(() => {
    localStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0')
  }, [collapsed])

  return (
    <div className={`shell ${collapsed ? 'is-collapsed' : ''} ${drawer ? 'drawer-open' : ''}`}>
      <aside className="sidebar" aria-label="Sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            CT
          </span>
          <span className="brand-text">Control Tower</span>
          <button
            className="icon-btn brand-toggle"
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-pressed={collapsed}
            onClick={() => setCollapsed((c) => !c)}
          >
            <IconSidebar />
          </button>
        </div>
        <nav className="nav" aria-label="Main">
          {NAV.map((g) => (
            <div className="nav-group" key={g.heading}>
              <span className="nav-heading">{g.heading}</span>
              {g.items.map(({ to, label, icon: I, badge }) => {
                const count = badge === 'exceptions' ? live.openExceptions : undefined
                return (
                  <NavLink key={to} to={to} title={collapsed ? label : undefined}>
                    <I />
                    <span className="nav-label">{label}</span>
                    {count != null && count > 0 && (
                      <span className="nav-count" aria-label={`${count} open`}>
                        {count}
                      </span>
                    )}
                  </NavLink>
                )
              })}
            </div>
          ))}
        </nav>
        <section className="live" aria-label="Live data">
          <h2 className="live-title">Live data</h2>
          <LiveRow to="/exceptions?status=OPEN" label="Open exceptions" value={live.openExceptions} tone="bad" />
          <LiveRow to="/orders?exception_type=LATE_VS_REQUESTED&status=CONFIRMED&status=FULFILLING" label="Late orders" value={live.lateOrders} tone="bad" />
          <LiveRow to="/orders?exception_type=UNPROMISABLE&status=CONFIRMED&status=FULFILLING" label="Unpromisable orders" value={live.unpromisableOrders} tone="bad" />
          <LiveRow to="/supply" label="Inbound receipts" value={live.inbound} />
          <LiveRow to="/supply?view=overdue" label="Overdue receipts" value={live.overdueReceipts} tone="warn" />
        </section>
      </aside>
      <div className="drawer-scrim" onClick={() => setDrawer(false)} aria-hidden="true" />
      <div className="main-col">
        <TopBar openExceptions={live.openExceptions} onMenu={() => setDrawer(true)} />
        <main className="content" id="main">
          <Outlet />
        </main>
      </div>
      <Toaster />
    </div>
  )
}

function TopBar({ openExceptions, onMenu }: { openExceptions?: number; onMenu: () => void }) {
  const navigate = useNavigate()
  const ref = useRef<HTMLInputElement>(null)
  const [q, setQ] = useState('')
  const mac = typeof navigator !== 'undefined' && /Mac/i.test(navigator.platform)

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        ref.current?.focus()
        ref.current?.select()
      }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [])

  return (
    <header className="topbar">
      <button className="icon-btn topbar-menu" aria-label="Open navigation" onClick={onMenu}>
        <IconMenu />
      </button>
      <form
        className="global-search"
        role="search"
        onSubmit={(e) => {
          e.preventDefault()
          const v = q.trim()
          navigate(v ? `/orders?q=${encodeURIComponent(v)}` : '/orders')
          ref.current?.blur()
        }}
      >
        <IconSearch />
        <input ref={ref} type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search orders by number or customer…" aria-label="Quick search" />
        <kbd>{mac ? '⌘K' : 'Ctrl K'}</kbd>
      </form>
      <div className="topbar-right">
        <Link className="icon-btn icon-btn-bordered bell" to="/exceptions?status=OPEN" aria-label={`Exceptions: ${openExceptions ?? 0} open`} title="Open exceptions">
          <IconBell />
          {!!openExceptions && <span className="bell-dot">{openExceptions > 99 ? '99+' : openExceptions}</span>}
        </Link>
        <UserMenu />
      </div>
    </header>
  )
}

function UserMenu() {
  const dispatch = useAppDispatch()
  const ref = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const close = (e: Event) => {
      const el = ref.current
      if (!el?.open) return
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !el.contains(e.target as Node)) el.open = false
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [])
  return (
    <details className="menu user-menu" ref={ref}>
      <summary className="user-chip">
        <span className="avatar" aria-hidden="true">
          PL
        </span>
        <span className="user-name">Planner</span>
        <IconChevronDown size={14} />
      </summary>
      <div className="menu-items">
        <p className="menu-note">Signed in with an API token</p>
        <MenuButton onClick={() => dispatch(signedOut())} icon={<IconLogout />}>
          Sign out
        </MenuButton>
      </div>
    </details>
  )
}

const MenuButton = ({ onClick, icon, children }: { onClick: () => void; icon: ReactNode; children: ReactNode }) => (
  <button onClick={onClick}>
    {icon}
    {children}
  </button>
)
