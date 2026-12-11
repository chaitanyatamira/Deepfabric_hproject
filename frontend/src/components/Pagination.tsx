interface Props {
  total: number
  limit: number
  offset: number
  onChange: (offset: number) => void
}

export function Pagination({ total, limit, offset, onChange }: Props) {
  if (total <= limit) return <div className="pager muted">{total} total</div>
  const from = offset + 1
  const to = Math.min(offset + limit, total)
  return (
    <div className="pager">
      <span className="muted">
        {from}–{to} of {total}
      </span>
      <button className="btn btn-small" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
        Previous
      </button>
      <button className="btn btn-small" disabled={to >= total} onClick={() => onChange(offset + limit)}>
        Next
      </button>
    </div>
  )
}
