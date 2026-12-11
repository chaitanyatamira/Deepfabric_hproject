import { useState } from 'react'
import { useAppDispatch } from '../../app/hooks'
import { signedIn } from './authSlice'

export function LoginPage() {
  const dispatch = useAppDispatch()
  const [token, setToken] = useState('')
  return (
    <div className="login">
      <form
        className="login-card"
        onSubmit={(e) => {
          e.preventDefault()
          if (token.trim()) dispatch(signedIn(token.trim()))
        }}
      >
        <h1>Control Tower</h1>
        <p className="muted">Order promising &amp; inventory. Sign in with your planner API token.</p>
        <label className="field">
          <span className="field-label">API token</span>
          <input type="password" autoFocus value={token} onChange={(e) => setToken(e.target.value)} />
          <span className="field-hint">
            Local dev: <code>dev-planner-token</code> (create others with <code>python -m app.cli create-user</code>)
          </span>
        </label>
        <button className="btn btn-primary" type="submit" disabled={!token.trim()}>
          Sign in
        </button>
      </form>
    </div>
  )
}
