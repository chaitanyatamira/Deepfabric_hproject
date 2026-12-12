import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useCreateOrderMutation } from '../api/api'
import type { Priority } from '../api/types'
import { Field } from '../components/ActionDialog'
import { PageHeader, SectionHeader } from '../components/ui'
import { parseError } from '../lib/errors'
import { useIdempotencyKey, useToast } from '../lib/hooks'
import { useLookups } from '../lib/lookups'

interface LineDraft {
  key: number
  sku_id: string
  qty: string
  preferred_location_id: string
}

let nextKey = 1
const blankLine = (): LineDraft => ({ key: nextKey++, sku_id: '', qty: '', preferred_location_id: '' })

export function NewOrderPage() {
  const navigate = useNavigate()
  const toast = useToast()
  const { skus, locations } = useLookups()
  const [createOrder, { isLoading }] = useCreateOrderMutation()
  const [error, setError] = useState<string | null>(null)

  const [orderNumber, setOrderNumber] = useState('')
  const [customer, setCustomer] = useState('')
  const [priority, setPriority] = useState<Priority>('MED')
  const [requested, setRequested] = useState('')
  const [prefLoc, setPrefLoc] = useState('')
  const [lines, setLines] = useState<LineDraft[]>([blankLine()])

  const setLine = (key: number, patch: Partial<LineDraft>) =>
    setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)))

  const validLines = lines.filter((l) => l.sku_id && Number(l.qty) > 0)
  const incomplete = lines.some((l) => (l.sku_id || l.qty) && !(l.sku_id && Number.isInteger(Number(l.qty)) && Number(l.qty) > 0))
  const canSave = orderNumber.trim() && customer.trim() && !incomplete

  const body = {
    order_number: orderNumber.trim(),
    customer_name: customer.trim(),
    priority,
    requested_ship_date: requested || null,
    preferred_location_id: prefLoc ? Number(prefLoc) : null,
    lines: validLines.map((l) => ({
      sku_id: Number(l.sku_id),
      qty: Number(l.qty),
      preferred_location_id: l.preferred_location_id ? Number(l.preferred_location_id) : null,
    })),
  }
  const idemKey = useIdempotencyKey(body)

  const submit = async (confirm: boolean) => {
    setError(null)
    try {
      const o = await createOrder({
        idempotencyKey: `${idemKey}-${confirm ? 'c' : 'd'}`,
        body: { ...body, confirm },
      }).unwrap()
      toast('success', confirm ? `Order ${o.order_number} confirmed and planned.` : `Draft ${o.order_number} saved.`)
      navigate(`/orders/${o.id}`)
    } catch (err) {
      setError(parseError(err).message)
    }
  }

  return (
    <div className="page narrow">
      <PageHeader
        crumbs={[{ label: 'Orders', to: '/orders' }, { label: 'New order' }]}
        title="New order"
        description="Save a draft to hold the order without stock, or confirm it to allocate supply and get a promise date for every line."
      />
      <form className="form" onSubmit={(e) => e.preventDefault()}>
        <section className="panel panel-pad form">
        <h2>Order</h2>
        <div className="grid-2">
          <Field label="Order number">
            <input value={orderNumber} onChange={(e) => setOrderNumber(e.target.value)} required maxLength={64} />
          </Field>
          <Field label="Customer">
            <input value={customer} onChange={(e) => setCustomer(e.target.value)} required maxLength={255} />
          </Field>
          <Field label="Priority">
            <select value={priority} onChange={(e) => setPriority(e.target.value as Priority)}>
              <option value="HIGH">HIGH</option>
              <option value="MED">MED</option>
              <option value="LOW">LOW</option>
            </select>
          </Field>
          <Field label="Requested ship date" hint="Optional. Used to flag late promises.">
            <input type="date" value={requested} onChange={(e) => setRequested(e.target.value)} />
          </Field>
          <Field label="Preferred location" hint="Optional. Lines without their own preference use this.">
            <select value={prefLoc} onChange={(e) => setPrefLoc(e.target.value)}>
              <option value="">Any (system chooses)</option>
              {locations.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.code} — {l.name}
                  {l.is_active ? '' : ' (inactive)'}
                </option>
              ))}
            </select>
          </Field>
        </div>

        </section>
        <section className="section">
        <SectionHeader title="Lines" count={lines.length} />
        <div className="table-wrap">
        <table className="table table-compact" aria-label="Order lines">
          <thead>
            <tr>
              <th>SKU</th>
              <th className="col-qty">Qty</th>
              <th>Preferred location</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={l.key}>
                <td>
                  <select aria-label={`Line ${i + 1} SKU`} value={l.sku_id} onChange={(e) => setLine(l.key, { sku_id: e.target.value })}>
                    <option value="">Select SKU…</option>
                    {skus
                      .filter((s) => s.is_active)
                      .map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.sku_code} — {s.name}
                        </option>
                      ))}
                  </select>
                </td>
                <td>
                  <input
                    aria-label={`Line ${i + 1} quantity`}
                    type="number"
                    min={1}
                    step={1}
                    value={l.qty}
                    onChange={(e) => setLine(l.key, { qty: e.target.value })}
                  />
                </td>
                <td>
                  <select value={l.preferred_location_id} onChange={(e) => setLine(l.key, { preferred_location_id: e.target.value })}>
                    <option value="">Order default</option>
                    {locations.map((loc) => (
                      <option key={loc.id} value={loc.id}>
                        {loc.code}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    disabled={lines.length === 1}
                    onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
        <div>
          <button type="button" className="btn btn-sm" onClick={() => setLines((ls) => [...ls, blankLine()])}>
            + Add line
          </button>
        </div>
        </section>

        {incomplete && <p className="text-bad small">Each line needs a SKU and a whole-number quantity above zero.</p>}
        {error && (
          <div className="alert alert-error" role="alert">
            <span className="alert-icon" aria-hidden="true">!</span>
            <div className="alert-text">{error}</div>
          </div>
        )}

        <div className="actions form-actions">
          <span className="muted small spacer">Drafts hold no stock. Confirming allocates supply and computes a promise date for every line.</span>
          <button type="button" className="btn btn-ghost" onClick={() => navigate('/orders')}>
            Cancel
          </button>
          <button type="button" className="btn" disabled={!canSave || isLoading} onClick={() => submit(false)}>
            Save draft
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!canSave || validLines.length === 0 || isLoading}
            onClick={() => submit(true)}
          >
            {isLoading ? 'Saving…' : 'Confirm & promise'}
          </button>
        </div>
      </form>
    </div>
  )
}
