import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import * as api from '../api'
import type { User } from '../types'

export default function Login({ onAuth }: { onAuth: (user: User) => void }) {
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const user = await api.login(email, password)
      onAuth(user)
      navigate('/questions')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth-wrap">
      <section className="paper auth-card" aria-label="Log in">
        <h1>Log in</h1>
        <p className="meta">Sign in to manage and test your assessment questions.</p>
        {error && <div className="error" role="alert">{error}</div>}
        <form onSubmit={submit} className="auth-form">
          <label>
            <span>Email</span>
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="demo@fairgrade.local"
            />
          </label>
          <label>
            <span>Password</span>
            <input
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <button type="submit" className="grade" disabled={busy}>
            {busy ? 'Signing in…' : 'Log in'}
          </button>
        </form>
        <p className="auth-switch">
          New recruiter? <Link to="/signup">Create an account</Link>
        </p>
      </section>
    </main>
  )
}
