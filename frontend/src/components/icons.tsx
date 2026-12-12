import type { ReactNode, SVGProps } from 'react'

/** Small line icons: 16px grid, 1.5px stroke, currentColor. Decorative by default (aria-hidden). */
type P = SVGProps<SVGSVGElement> & { size?: number }

function Svg({ size = 16, children, ...rest }: P & { children: ReactNode }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {children}
    </svg>
  )
}

export const IconOrders = (p: P) => (
  <Svg {...p}>
    <rect x="2.5" y="2" width="11" height="12" rx="1.5" />
    <path d="M5.5 5.5h5M5.5 8h5M5.5 10.5h3" />
  </Svg>
)
export const IconAlert = (p: P) => (
  <Svg {...p}>
    <path d="M8 2.2 14.2 13H1.8L8 2.2Z" />
    <path d="M8 6.5v2.8M8 11.2v.1" />
  </Svg>
)
export const IconTruck = (p: P) => (
  <Svg {...p}>
    <path d="M1.5 4h8v7h-8zM9.5 6.5h2.7l2.3 2.3V11h-5" />
    <circle cx="4.5" cy="11.8" r="1.2" />
    <circle cx="11.8" cy="11.8" r="1.2" />
  </Svg>
)
export const IconBox = (p: P) => (
  <Svg {...p}>
    <path d="M8 1.8 14 5v6L8 14.2 2 11V5l6-3.2Z" />
    <path d="M2 5l6 3.2L14 5M8 8.2v6" />
  </Svg>
)
export const IconPin = (p: P) => (
  <Svg {...p}>
    <path d="M8 14s4.5-4.2 4.5-7.5a4.5 4.5 0 0 0-9 0C3.5 9.8 8 14 8 14Z" />
    <circle cx="8" cy="6.5" r="1.6" />
  </Svg>
)
export const IconHistory = (p: P) => (
  <Svg {...p}>
    <path d="M2.5 8a5.5 5.5 0 1 0 1.6-3.9M2.5 2.5v2.2h2.2" />
    <path d="M8 5.2V8l2 1.3" />
  </Svg>
)
export const IconNote = (p: P) => (
  <Svg {...p}>
    <path d="M3 2.5h7l3 3v8H3z" />
    <path d="M10 2.5v3h3M5.5 8.5h5M5.5 11h3" />
  </Svg>
)
export const IconSearch = (p: P) => (
  <Svg {...p}>
    <circle cx="7" cy="7" r="4.5" />
    <path d="m10.5 10.5 3 3" />
  </Svg>
)
export const IconBell = (p: P) => (
  <Svg {...p}>
    <path d="M4 11V7a4 4 0 0 1 8 0v4l1 1.5H3L4 11Z" />
    <path d="M6.5 14h3" />
  </Svg>
)
export const IconPlus = (p: P) => (
  <Svg {...p}>
    <path d="M8 3v10M3 8h10" />
  </Svg>
)
export const IconDownload = (p: P) => (
  <Svg {...p}>
    <path d="M8 2.5v7.5M5 7l3 3 3-3M3 12.5h10" />
  </Svg>
)
export const IconSliders = (p: P) => (
  <Svg {...p}>
    <path d="M2.5 4.5h6M11.5 4.5h2M2.5 11.5h2M7.5 11.5h6" />
    <circle cx="10" cy="4.5" r="1.5" />
    <circle cx="6" cy="11.5" r="1.5" />
  </Svg>
)
export const IconChevronDown = (p: P) => (
  <Svg {...p}>
    <path d="m4.5 6.5 3.5 3.5 3.5-3.5" />
  </Svg>
)
export const IconChevronLeft = (p: P) => (
  <Svg {...p}>
    <path d="M9.5 4 5.5 8l4 4" />
  </Svg>
)
export const IconChevronRight = (p: P) => (
  <Svg {...p}>
    <path d="m6.5 4 4 4-4 4" />
  </Svg>
)
export const IconSidebar = (p: P) => (
  <Svg {...p}>
    <rect x="2" y="2.5" width="12" height="11" rx="1.5" />
    <path d="M6 2.5v11" />
  </Svg>
)
export const IconLogout = (p: P) => (
  <Svg {...p}>
    <path d="M6.5 13.5H3.5a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h3M10.5 11l3-3-3-3M13.5 8H6.5" />
  </Svg>
)
export const IconCalendar = (p: P) => (
  <Svg {...p}>
    <rect x="2" y="3" width="12" height="11" rx="1.5" />
    <path d="M2 6.5h12M5.5 1.8v2.4M10.5 1.8v2.4" />
  </Svg>
)
export const IconX = (p: P) => (
  <Svg {...p}>
    <path d="m4 4 8 8M12 4l-8 8" />
  </Svg>
)

/** Sort indicator for table headers: both arrows, the active one emphasised. */
export function SortArrows({ dir }: { dir: 'asc' | 'desc' | null }) {
  return (
    <svg className="sort-arrows" width="8" height="11" viewBox="0 0 8 11" aria-hidden="true">
      <path d="M4 1 7 4.5H1Z" className={dir === 'asc' ? 'on' : ''} />
      <path d="M4 10 1 6.5h6Z" className={dir === 'desc' ? 'on' : ''} />
    </svg>
  )
}
export const IconMenu = (p: P) => (
  <Svg {...p}>
    <path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11" />
  </Svg>
)
export const IconCheck = (p: P) => (
  <Svg {...p}>
    <path d="m3 8.5 3.2 3L13 4.5" />
  </Svg>
)
export const IconEdit = (p: P) => (
  <Svg {...p}>
    <path d="M10.5 2.5 13.5 5.5 5.5 13.5H2.5v-3z" />
    <path d="m9 4 3 3" />
  </Svg>
)
