import { useEffect, useState, type ReactNode } from 'react'
import type { PlanChange } from '../api/types'
import { api, isDryRun, PLAN_TAGS, type Maybe } from '../api/api'
import { useAppDispatch } from '../app/hooks'
import { parseError } from '../lib/errors'
import { useToast } from '../lib/hooks'
import { Modal } from './Modal'
import { PlanChanges } from './PlanChanges'

interface Props {
  title: string
  onClose: () => void
  children: ReactNode
  /** Changes whenever the form inputs change, so a stale preview is discarded. */
  inputsKey: string
  canSubmit: boolean
  applyLabel: string
  successMessage: string
  danger?: boolean
  /** Runs the action with dry_run=true. Omit for actions the API cannot preview. */
  preview?: () => Promise<Maybe<unknown>>
  apply: () => Promise<unknown>
}

/** Fill in → (optional) preview impact → apply. Every plan-changing action in the UI goes through this. */
export function ActionDialog(p: Props) {
  const toast = useToast()
  const dispatch = useAppDispatch()
  const [changes, setChanges] = useState<PlanChange[] | null>(null)
  const [busy, setBusy] = useState<'preview' | 'apply' | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setChanges(null)
    setError(null)
  }, [p.inputsKey])

  const run = async (kind: 'preview' | 'apply') => {
    setBusy(kind)
    setError(null)
    try {
      if (kind === 'preview' && p.preview) {
        const r = await p.preview()
        setChanges(isDryRun(r) ? r.plan_changes : [])
      } else {
        await p.apply()
        toast('success', p.successMessage)
        p.onClose()
      }
    } catch (err) {
      const e = parseError(err)
      setError(e.message)
      // Someone else changed the record: pull fresh data so the next attempt carries the new version.
      if (e.stale) dispatch(api.util.invalidateTags([...PLAN_TAGS, 'Location']))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Modal
      title={p.title}
      onClose={p.onClose}
      wide={!!changes?.length}
      footer={
        <>
          {p.preview && !changes && (
            <span className="modal-foot-hint">Preview shows which orders' promises would move.</span>
          )}
          <button className="btn btn-ghost" onClick={p.onClose}>
            Close
          </button>
          {p.preview && (
            <button className="btn" disabled={!p.canSubmit || busy !== null} onClick={() => run('preview')}>
              {busy === 'preview' ? 'Previewing…' : 'Preview impact'}
            </button>
          )}
          <button
            className={`btn ${p.danger ? 'btn-danger' : 'btn-primary'}`}
            disabled={!p.canSubmit || busy !== null}
            onClick={() => run('apply')}
          >
            {busy === 'apply' ? 'Working…' : p.applyLabel}
          </button>
        </>
      }
    >
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          if (p.canSubmit && !busy) run(p.preview && !changes ? 'preview' : 'apply')
        }}
      >
        {p.children}
        <button type="submit" hidden />
      </form>
      {error && (
        <div className="alert alert-error" role="alert">
          <span className="alert-icon" aria-hidden="true">!</span>
          <div className="alert-text">{error}</div>
        </div>
      )}
      {changes && (
        <section className="preview" aria-label="Impact preview">
          <h3>Impact preview</h3>
          <PlanChanges changes={changes} />
        </section>
      )}
    </Modal>
  )
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  )
}
