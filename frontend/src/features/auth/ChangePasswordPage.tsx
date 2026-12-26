import type { FormEvent } from 'react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../../api/endpoints'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import { Button } from '../../components/ui/Button'
import { FieldError, Input, Label } from '../../components/ui/Input'
import { AuthCard } from './AuthCard'

export function ChangePasswordPage() {
  const navigate = useNavigate()
  const user = useAuthStore((s) => s.user)
  const setUser = useAuthStore((s) => s.setUser)
  const clearSession = useAuthStore((s) => s.clearSession)
  const pushToast = useUiStore((s) => s.pushToast)

  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    if (newPassword.length < 8) {
      setError('New password must be at least 8 characters long.')
      return
    }
    if (newPassword !== confirmPassword) {
      setError('New passwords do not match.')
      return
    }
    if (newPassword === currentPassword) {
      setError('New password must be different from your current password.')
      return
    }
    setSubmitting(true)
    try {
      const result = await authApi.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      })
      if (result && 'must_change_password' in result) {
        setUser(result)
      } else if (result && 'user' in result && result.user) {
        setUser(result.user)
      } else {
        const refreshed = await authApi.me().catch(() => null)
        if (refreshed) {
          setUser(refreshed)
        } else if (user) {
          setUser({ ...user, must_change_password: false })
        }
      }
      pushToast('Password updated successfully.', 'success')
      navigate('/', { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to change password.')
    } finally {
      setSubmitting(false)
    }
  }

  const handleSignOut = async () => {
    try {
      await authApi.logout()
    } catch {
      // ignore
    }
    clearSession()
    navigate('/login', { replace: true })
  }

  return (
    <AuthCard
      title="Password change required"
      subtitle="Please set a new password before continuing to AnyBot."
    >
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <div>
          <Label htmlFor="cp-current">Current / Temporary password</Label>
          <Input
            id="cp-current"
            type="password"
            autoComplete="current-password"
            required
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            className="mt-1"
          />
        </div>
        <div>
          <Label htmlFor="cp-new">New password (min 8 characters)</Label>
          <Input
            id="cp-new"
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            className="mt-1"
          />
        </div>
        <div>
          <Label htmlFor="cp-confirm">Confirm new password</Label>
          <Input
            id="cp-confirm"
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
          {submitting ? 'Updating password…' : 'Update password & continue'}
        </Button>
      </form>
      <div className="mt-4 text-center">
        <button
          type="button"
          onClick={() => void handleSignOut()}
          className="text-xs text-slate-500 hover:underline dark:text-slate-400"
        >
          Sign out instead
        </button>
      </div>
    </AuthCard>
  )
}
