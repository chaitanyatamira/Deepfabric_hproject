import { useState } from 'react'
import { useCreateLocationMutation, useLocationsQuery, useUpdateLocationMutation } from '../api/api'
import type { Location } from '../api/types'
import { ActionDialog, Field } from '../components/ActionDialog'
import { DataState } from '../components/DataState'
import { Badge } from '../components/ui'
import { useIdempotencyKey } from '../lib/hooks'

export function LocationsPage() {
  const { data, isLoading, error, refetch } = useLocationsQuery()
  const [dialog, setDialog] = useState<{ loc?: Location } | null>(null)
  return (
    <div className="page">
      <header className="page-head">
        <h1>Locations</h1>
        <button className="btn btn-primary" onClick={() => setDialog({})}>
          New location
        </button>
      </header>
      <DataState isLoading={isLoading} error={error} onRetry={refetch} isEmpty={data?.length === 0} empty="No locations yet.">
        <table className="table" aria-label="Locations">
          <thead>
            <tr>
              <th>Code</th>
              <th>Name</th>
              <th>Timezone</th>
              <th>Handling days</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data?.map((l) => (
              <tr key={l.id} className={l.is_active ? '' : 'dim'}>
                <td>{l.code}</td>
                <td>{l.name}</td>
                <td>{l.timezone ?? <span className="muted">default</span>}</td>
                <td>{l.handling_days}</td>
                <td>{l.is_active ? <Badge tone="good">active</Badge> : <Badge tone="muted">inactive</Badge>}</td>
                <td>
                  <button className="btn btn-small" onClick={() => setDialog({ loc: l })}>
                    Edit
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </DataState>
      {dialog && <LocationDialog loc={dialog.loc} onClose={() => setDialog(null)} />}
    </div>
  )
}

function LocationDialog({ loc, onClose }: { loc?: Location; onClose: () => void }) {
  const [create] = useCreateLocationMutation()
  const [update] = useUpdateLocationMutation()
  const [code, setCode] = useState(loc?.code ?? '')
  const [name, setName] = useState(loc?.name ?? '')
  const [tz, setTz] = useState(loc?.timezone ?? '')
  const [handling, setHandling] = useState(String(loc?.handling_days ?? 0))
  const [active, setActive] = useState(loc?.is_active ?? true)
  const h = Number(handling)
  const body = { code: code.trim(), name: name.trim(), timezone: tz.trim() || null, handling_days: h, is_active: active }
  const idemKey = useIdempotencyKey(body)
  return (
    <ActionDialog
      title={loc ? `Edit ${loc.code}` : 'New location'}
      onClose={onClose}
      inputsKey=""
      canSubmit={!!code.trim() && !!name.trim() && Number.isInteger(h) && h >= 0}
      applyLabel={loc ? 'Save' : 'Create'}
      successMessage={loc ? 'Location updated; orders re-planned.' : 'Location created.'}
      apply={() =>
        loc
          ? update({ id: loc.id, body: { expected_version: loc.version, name: body.name, timezone: body.timezone, handling_days: h, is_active: active } }).unwrap()
          : create({ idempotencyKey: idemKey, body }).unwrap()
      }
    >
      <Field label="Code">
        <input value={code} onChange={(e) => setCode(e.target.value)} disabled={!!loc} maxLength={32} autoFocus={!loc} />
      </Field>
      <Field label="Name">
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={128} />
      </Field>
      <Field label="Timezone" hint="IANA name, e.g. America/Chicago. Decides what 'today' means for promises here.">
        <input value={tz} onChange={(e) => setTz(e.target.value)} placeholder="America/New_York" />
      </Field>
      <Field label="Handling days" hint="Added to every promise from this location (pick/pack time).">
        <input type="number" min={0} step={1} value={handling} onChange={(e) => setHandling(e.target.value)} />
      </Field>
      <label className="check">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active (new allocations can use it)
      </label>
    </ActionDialog>
  )
}
