import type { FormEvent } from 'react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../../api/endpoints'
import { useAuthStore } from '../../stores/authStore'
import { Button } from '../../components/ui/Button'
import { FieldError, Input, Label } from '../../components/ui/Input'
import { AuthCard } from './AuthCard'

export function SetupPage() {
  const navigate = useNavigate()
  const setSession = useAuthStore((s) => s.setSession)
  const setSetupStatus = useAuthStore((s) => s.setSetupStatus)
  const setupStatus = useAuthStore((s) => s.setupStatus)

  const [email, setEmail] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    if (password.length < 8) {
      setError('Password must be at least 8 characters long.')
      return
    }
    if (password !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }
    setSubmitting(true)
    try {
      const session = await authApi.setup({
        email: email.trim(),
        username: username.trim(),
        password,
      })
      setSession(session)
      setSetupStatus({
        needs_setup: false,
        allow_registration: setupStatus?.allow_registration ?? false,
      })
      navigate('/', { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Setup failed.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthCard
      title="Set up AnyBot"
      subtitle="Create the initial administrator account for this server."
    >
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <div>
          <Label htmlFor="setup-email">Admin Email</Label>
          <Input
            id="setup-email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="admin@example.com"
            className="mt-1"
          />
        </div>
        <div>
          <Label htmlFor="setup-username">Username</Label>
          <Input
            id="setup-username"
            type="text"
            autoComplete="username"
            required
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="admin"
            className="mt-1"
          />
        </div>
        <div>
          <Label htmlFor="setup-password">Password (min 8 characters)</Label>
          <Input
            id="setup-password"
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1"
          />
        </div>
        <div>
          <Label htmlFor="setup-confirm">Confirm Password</Label>
          <Input
            id="setup-confirm"
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            className="mt-1"
          />
        </div>
        <FieldError message={error} />
        <Button type="submit" variant="primary" disabled={submitting} className="w-full">
          {submitting ? 'Creating admin…' : 'Create Admin Account'}
        </Button>
      </form>
    </AuthCard>
  )
}
