import { useState } from 'react'
import { useAppDispatch, useAppSelector } from '../../app/hooks'
import { signedIn } from './authSlice'

export function LoginPage() {
  const dispatch = useAppDispatch()
  const [token, setToken] = useState('')
  const rejected = useAppSelector((s) => s.auth.rejected)
  const [empty, setEmpty] = useState(false)
  return (
    <main className="login">
      <form
        className="login-card"
        onSubmit={(e) => {
          e.preventDefault()
          if (token.trim()) dispatch(signedIn(token.trim()))
          else setEmpty(true)
        }}
      >
        <div className="login-head">
          <div className="login-brand">
            <span className="brand-mark" aria-hidden="true">
              CT
            </span>
            <h1>Control Tower</h1>
          </div>
          <p className="muted">Promise dates you can stand behind: orders, supply and exceptions in one place. Sign in with your planner API token.</p>
        </div>
        {rejected && (
          <div className="alert alert-error" role="alert">
            That token wasn&apos;t accepted. Check it and try again, or ask an admin for a new one.
          </div>
        )}
        <label className="field">
          <span className="field-label">API token</span>
          <input
            type="password"
            autoFocus
            autoComplete="current-password"
            value={token}
            aria-invalid={empty || rejected || undefined}
            aria-describedby={empty ? 'token-empty' : undefined}
            onChange={(e) => (setToken(e.target.value), setEmpty(false))}
          />
          {empty && (
            <span className="field-error" id="token-empty">
              Enter your API token.
            </span>
          )}
          <span className="field-hint">
            Local dev: <code>dev-planner-token</code>. Create others with <code>python -m app.cli create-user</code>.
          </span>
        </label>
        <button className="btn btn-primary" type="submit">
          Sign in
        </button>
      </form>
    </main>
  )
}
