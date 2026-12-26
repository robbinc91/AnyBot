import type { FormEvent } from 'react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { authApi } from '../../api/endpoints'
import { useAuthStore } from '../../stores/authStore'
import { Button } from '../../components/ui/Button'
import { FieldError, Input, Label } from '../../components/ui/Input'
import { AuthCard } from './AuthCard'

export function LoginPage() {
  const navigate = useNavigate()
  const setSession = useAuthStore((s) => s.setSession)
  const setupStatus = useAuthStore((s) => s.setupStatus)

  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      const session = await authApi.login({
        login: login.trim(),
        password,
      })
      setSession(session)
      if (session.user.must_change_password) {
        navigate('/change-password', { replace: true })
      } else {
        navigate('/', { replace: true })
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign in failed.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthCard title="Sign in to AnyBot" subtitle="Connect to your self-hosted AI workspace">
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <div>
          <Label htmlFor="login-identifier">Email or username</Label>
          <Input
            id="login-identifier"
            type="text"
            autoComplete="username"
            required
            value={login}
            onChange={(e) => setLogin(e.target.value)}
            placeholder="you@example.com"
            className="mt-1"
          />
        </div>
        <div>
          <Label htmlFor="login-password">Password</Label>
          <Input
            id="login-password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1"
          />
        </div>
        <FieldError message={error} />
        <Button type="submit" variant="primary" disabled={submitting} className="w-full">
          {submitting ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
      {setupStatus?.allow_registration && (
        <p className="mt-4 text-center text-xs text-slate-500 dark:text-slate-400">
          Need an account?{' '}
          <Link
            to="/register"
            className="font-medium text-indigo-600 hover:underline dark:text-indigo-400"
          >
            Create one
          </Link>
        </p>
      )}
    </AuthCard>
  )
}
