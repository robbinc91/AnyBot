import type { FormEvent } from 'react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { authApi, usersApi } from '../../api/endpoints'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import type { ThemePreference } from '../../lib/theme'
import { AppShell } from '../../components/layout/AppShell'
import { Button } from '../../components/ui/Button'
import { Badge } from '../../components/ui/Badge'
import { FieldError, Input, Label, Select } from '../../components/ui/Input'

export function ProfilePage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useAuthStore((s) => s.user)
  const setUser = useAuthStore((s) => s.setUser)
  const clearSession = useAuthStore((s) => s.clearSession)
  const theme = useUiStore((s) => s.theme)
  const setTheme = useUiStore((s) => s.setTheme)
  const pushToast = useUiStore((s) => s.pushToast)

  const [timezone, setTimezone] = useState(user?.timezone ?? 'UTC')
  const [profileSaving, setProfileSaving] = useState(false)
  const [profileError, setProfileError] = useState<string | null>(null)

  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [pwSaving, setPwSaving] = useState(false)
  const [pwError, setPwError] = useState<string | null>(null)

  const handleSaveProfile = async (e: FormEvent) => {
    e.preventDefault()
    setProfileError(null)
    setProfileSaving(true)
    try {
      const updated = await usersApi.updateMe({ timezone: timezone.trim() || 'UTC' })
      setUser(updated)
      pushToast('Profile updated.', 'success')
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : 'Failed to update profile.')
    } finally {
      setProfileSaving(false)
    }
  }

  const handlePasswordChange = async (e: FormEvent) => {
    e.preventDefault()
    setPwError(null)
    if (newPassword.length < 8) {
      setPwError('New password must be at least 8 characters.')
      return
    }
    setPwSaving(true)
    try {
      await authApi.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      })
      setCurrentPassword('')
      setNewPassword('')
      pushToast('Password changed.', 'success')
    } catch (err) {
      setPwError(err instanceof Error ? err.message : 'Failed to change password.')
    } finally {
      setPwSaving(false)
    }
  }

  const handleLogout = async () => {
    try {
      await authApi.logout()
    } catch {
      // ignore
    }
    clearSession()
    queryClient.clear()
    navigate('/login')
  }

  return (
    <AppShell title="Profile">
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-2xl space-y-6">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                  {user?.username}
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">{user?.email}</p>
              </div>
              <Badge tone="indigo" className="capitalize">
                {user?.role}
              </Badge>
            </div>
            <form onSubmit={(e) => void handleSaveProfile(e)} className="space-y-4">
              <div>
                <Label htmlFor="profile-tz">Timezone</Label>
                <Input
                  id="profile-tz"
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  placeholder="UTC"
                  className="mt-1"
                />
              </div>
              <div>
                <Label htmlFor="profile-theme">Theme preference</Label>
                <Select
                  id="profile-theme"
                  value={theme}
                  onChange={(e) => setTheme(e.target.value as ThemePreference)}
                  className="mt-1"
                >
                  <option value="system">System default</option>
                  <option value="light">Light</option>
                  <option value="dark">Dark</option>
                </Select>
              </div>
              <FieldError message={profileError} />
              <Button type="submit" variant="primary" size="sm" disabled={profileSaving}>
                {profileSaving ? 'Saving…' : 'Save Preferences'}
              </Button>
            </form>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <h2 className="mb-4 text-sm font-semibold text-slate-900 dark:text-slate-100">
              Change Password
            </h2>
            <form onSubmit={(e) => void handlePasswordChange(e)} className="space-y-3">
              <div>
                <Label htmlFor="pf-current">Current password</Label>
                <Input
                  id="pf-current"
                  type="password"
                  required
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  className="mt-1"
                />
              </div>
              <div>
                <Label htmlFor="pf-new">New password (min 8 characters)</Label>
                <Input
                  id="pf-new"
                  type="password"
                  required
                  minLength={8}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  className="mt-1"
                />
              </div>
              <FieldError message={pwError} />
              <Button type="submit" variant="secondary" size="sm" disabled={pwSaving}>
                {pwSaving ? 'Updating…' : 'Update Password'}
              </Button>
            </form>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <h2 className="mb-2 text-sm font-semibold text-slate-900 dark:text-slate-100">
              Session
            </h2>
            <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
              Sign out of AnyBot on this device and revoke your current refresh session.
            </p>
            <Button variant="danger" size="sm" onClick={() => void handleLogout()}>
              Sign out
            </Button>
          </section>
        </div>
      </div>
    </AppShell>
  )
}
