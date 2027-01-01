import { useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { ErrorState, LoadingSkeleton } from '../components/UI'
import useResource from '../hooks/useResource'
import { getAccount, login, logout, register } from '../services/api'
import { Session, useSession } from './session'
import LandingPage from '../pages/LandingPage'

export default function SessionProvider({ children }) {
  const stored = useResource(getAccount)
  const [accountOverride, setAccount] = useState(undefined)
  const account = accountOverride === undefined ? stored.data : accountOverride

  useEffect(() => {
    const expire = () => setAccount(null)
    window.addEventListener('insightforge:session-expired', expire)
    return () => window.removeEventListener('insightforge:session-expired', expire)
  }, [])

  async function authenticate(credentials, create) {
    const result = await (create ? register(credentials) : login(credentials))
    setAccount(result.user)
    return result.user
  }

  async function signOut() {
    await logout()
    setAccount(null)
  }

  if (stored.loading && accountOverride === undefined) return <div className="auth-load"><LoadingSkeleton label="Checking session" /></div>
  if (stored.error && accountOverride === undefined) return <div className="auth-load"><ErrorState error={stored.error} retry={stored.reload} /></div>
  return <Session.Provider value={{ account, authenticate, signOut }}>{children}</Session.Provider>
}

export function RequireAccount() {
  const { account } = useSession()
  const location = useLocation()
  if (!account && location.pathname === '/') return <LandingPage />
  return account ? <Outlet /> : <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
}
