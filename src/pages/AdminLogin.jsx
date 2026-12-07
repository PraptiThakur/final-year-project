import { useState } from 'react'
import './Admin.css'

const API_URL = ''

export default function AdminLogin({ onLoginSuccess, onBack }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setLoading(true)

    try {
      const response = await fetch(`${API_URL}/api/auth/login`, {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ email, password }),
      })

      if (!response.ok) {
        throw new Error('Invalid administrator credentials')
      }

      const user = await response.json()

      if (user.role !== 'admin') {
        await fetch(`${API_URL}/api/auth/logout`, {
          method: 'POST',
          credentials: 'include',
        })

        throw new Error('Administrator access required')
      }

      onLoginSuccess(user)
    } catch (err) {
      setError(err.message || 'Unable to sign in')
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="admin-login-page">
      <div className="admin-login-card">
        <img
          src="/images/coastal-logo.png"
          alt="Coastal Spill Monitoring"
          className="admin-logo"
        />

        <p className="admin-label">RESTRICTED SYSTEM ACCESS</p>

        <h1>Administrator Login</h1>

        <p className="admin-description">
          Sign in to manage officer accounts and system access.
        </p>

        <form onSubmit={handleSubmit}>
          <label htmlFor="admin-email">
            Administrator Email
          </label>

          <input
            id="admin-email"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="Enter administrator email"
            autoComplete="username"
            required
          />

          <label htmlFor="admin-password">
            Password
          </label>

          <input
            id="admin-password"
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Enter password"
            autoComplete="current-password"
            required
          />

          {error && (
            <p role="alert" style={{ color: '#ef4444' }}>
              {error}
            </p>
          )}

          <button
            type="submit"
            className="admin-submit"
            disabled={loading}
          >
            {loading ? 'Signing In...' : 'Sign In'}
          </button>
        </form>

        <p className="admin-security-note">
          This area is intended for designated system administrators only.
        </p>

        <button
          type="button"
          className="admin-back"
          onClick={onBack}
        >
          Back to Home
        </button>
      </div>
    </main>
  )
}
