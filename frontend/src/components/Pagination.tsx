interface Props {
  total: number
  limit: number
  offset: number
  onChange: (offset: number) => void
  noun?: string
}

export function Pagination({ total, limit, offset, onChange, noun = 'result' }: Props) {
  if (total <= limit) {
    return (
      <div className="pager">
        <span className="pager-count">
          {total} {total === 1 ? noun : `${noun}s`}
        </span>
      </div>
    )
  }
  const from = offset + 1
  const to = Math.min(offset + limit, total)
  return (
    <nav className="pager" aria-label="Pagination">
      <span className="pager-count">
        {from}–{to} of {total}
      </span>
      <div className="pager-buttons">
        <button className="btn btn-sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          <span aria-hidden="true">‹ </span>Previous
        </button>
        <button className="btn btn-sm" disabled={to >= total} onClick={() => onChange(offset + limit)}>
          Next<span aria-hidden="true"> ›</span>
        </button>
      </div>
    </nav>
  )
}
