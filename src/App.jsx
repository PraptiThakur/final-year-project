import { useEffect, useState } from 'react'

import LandingPage from './pages/LandingPage'
import Dashboard from './pages/Dashboard'
import AdminLogin from './pages/AdminLogin'
import AdminDashboard from './pages/AdminDashboard'

import { getCurrentUser, logout } from './lib/auth'

export default function App() {
  const [currentPage, setCurrentPage] = useState('loading')
  const [user, setUser] = useState(null)

  useEffect(() => {
    let cancelled = false

    async function restoreSession() {
      try {
        const currentUser = await getCurrentUser()

        if (cancelled) return

        setUser(currentUser)
        setCurrentPage(
          currentUser.role === 'admin'
            ? 'admin-dashboard'
            : 'dashboard'
        )
      } catch {
        if (!cancelled) {
          setUser(null)
          setCurrentPage('landing')
        }
      }
    }

    restoreSession()

    return () => {
      cancelled = true
    }
  }, [])

  function handleOfficerLogin(authenticatedUser) {
    if (!authenticatedUser || authenticatedUser.role !== 'officer') {
      return
    }

    setUser(authenticatedUser)
    setCurrentPage('dashboard')
  }

  function handleAdminLogin(authenticatedUser) {
    if (!authenticatedUser || authenticatedUser.role !== 'admin') {
      return
    }

    setUser(authenticatedUser)
    setCurrentPage('admin-dashboard')
  }

  async function handleLogout() {
    try {
      await logout()
    } catch (error) {
      console.error('Logout failed:', error)
      alert('Unable to sign out. Please try again.')
      return
    }

    setUser(null)
    setCurrentPage('landing')
  }

  if (currentPage === 'loading') {
    return (
      <main
        style={{
          minHeight: '100vh',
          display: 'grid',
          placeItems: 'center',
          background: '#061b2c',
          color: '#ffffff',
        }}
      >
        Verifying MarineGuard session...
      </main>
    )
  }

  if (currentPage === 'dashboard' && user?.role === 'officer') {
    return <Dashboard onLogout={handleLogout} />
  }

  if (currentPage === 'admin-login') {
    return (
      <AdminLogin
        onLoginSuccess={handleAdminLogin}
        onBack={() => setCurrentPage('landing')}
      />
    )
  }

  if (currentPage === 'admin-dashboard' && user?.role === 'admin') {
    return <AdminDashboard onLogout={handleLogout} />
  }

  return (
    <LandingPage
      onLoginSuccess={handleOfficerLogin}
      onAdminLogin={() => setCurrentPage('admin-login')}
    />
  )
}
