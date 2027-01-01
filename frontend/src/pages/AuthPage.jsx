import { useEffect, useRef, useState } from 'react'
import { ArrowRight, ChartNoAxesCombined, X } from 'lucide-react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { ErrorState } from '../components/UI'
import { useSession } from '../context/session'

export default function AuthPage({ registration = false, onModeChange }) {
  const dialog = useRef(null)
  const popup = Boolean(onModeChange)
  const { account, authenticate } = useSession()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const next = popup ? '/' : location.state?.from
  useEffect(() => {
    if (!popup) {
      window.scrollTo(0, 0)
      return
    }
    const node = dialog.current
    node?.showModal()
    return () => node?.close()
  }, [popup])
  if (account) return <Navigate to={typeof next === 'string' && next.startsWith('/') && !next.startsWith('//') ? next : '/'} replace />

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    setError(null)
    setBusy(true)
    try {
      await authenticate({ email, password }, registration)
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  const brand = <><span className="brand-mark"><ChartNoAxesCombined size={21} /></span><span>InsightForge<span className="brand-ai"> AI</span></span></>
  const switchLabel = registration ? 'Sign in' : 'Create an account'
  const panel =
    <section className="panel auth-panel" aria-labelledby="auth-title">
      {popup ? <span className="brand">{brand}</span> : <Link to="/" className="brand">{brand}</Link>}
      <h1 id="auth-title">{registration ? 'Create your account' : 'Sign in'}</h1>
      <p>{registration ? 'Create a private workspace for your datasets and analyses.' : 'Open your datasets and analysis history.'}</p>
      {error && <ErrorState error={error} />}
      <form className="auth-form" onSubmit={submit}>
        <label className="field"><span>Email address</span><input type="email" autoComplete="username" maxLength={254} required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        <label className="field"><span>Password</span><input type="password" autoComplete={registration ? 'new-password' : 'current-password'} minLength={12} maxLength={128}
          required value={password} aria-describedby={registration ? 'password-hint' : undefined} onChange={(event) => setPassword(event.target.value)} /></label>
        {registration && <small id="password-hint">Use at least 12 characters.</small>}
        <button className="button primary" type="submit" disabled={busy}>{busy ? 'Please wait…' : registration ? 'Create account' : 'Sign in'}<ArrowRight size={17} /></button>
      </form>
      <div>{registration ? 'Already have an account?' : 'New to InsightForge?'}{' '}
        {popup
          ? <button className="text-link" disabled={busy} onClick={() => onModeChange(registration ? 'login' : 'register')}>{switchLabel}</button>
          : <Link className="text-link" to={registration ? '/login' : '/register'} state={location.state}>{switchLabel}</Link>}
      </div>
    </section>
  if (!popup) return <main className="auth-page">{panel}</main>
  return <dialog ref={dialog} className="auth-dialog" aria-labelledby="auth-title"
    onCancel={event => { event.preventDefault(); if (!busy) onModeChange(null) }}
    onClick={event => { if (!busy && event.target === event.currentTarget) onModeChange(null) }}>
    {panel}
    <button className="auth-close" aria-label="Close dialog" disabled={busy} onClick={() => onModeChange(null)}><X size={19} /></button>
  </dialog>
}
