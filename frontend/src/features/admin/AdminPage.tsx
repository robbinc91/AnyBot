import type { FormEvent } from 'react'
import { useState } from 'react'
import { Navigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound, Plus, Shield, UserCheck, UserX } from 'lucide-react'
import { adminApi, providersApi } from '../../api/endpoints'
import type { AdminSettings, User, UserRole, WebSearchBackend } from '../../types/api'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import { formatDateTime } from '../../lib/format'
import { AppShell } from '../../components/layout/AppShell'
import { Button } from '../../components/ui/Button'
import { Badge } from '../../components/ui/Badge'
import { FieldError, Input, Label, Select } from '../../components/ui/Input'
import { Modal } from '../../components/ui/Modal'
import { Spinner } from '../../components/ui/Spinner'

export function AdminPage() {
  const user = useAuthStore((s) => s.user)
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const [createOpen, setCreateOpen] = useState(false)
  const [newUser, setNewUser] = useState({
    email: '',
    username: '',
    password: '',
    role: 'user' as UserRole,
  })
  const [createError, setCreateError] = useState<string | null>(null)

  const [resetTarget, setResetTarget] = useState<User | null>(null)
  const [tempPassword, setTempPassword] = useState('')
  const [resetError, setResetError] = useState<string | null>(null)

  const [settingsEdits, setSettingsEdits] = useState<Partial<AdminSettings>>({})

  const isAdmin = user?.role === 'admin'

  const { data: users = [], isLoading: loadingUsers } = useQuery({
    queryKey: ['admin-users'],
    queryFn: adminApi.listUsers,
    enabled: isAdmin,
  })

  const { data: settings } = useQuery({
    queryKey: ['admin-settings'],
    queryFn: adminApi.getSettings,
    enabled: isAdmin,
  })

  const { data: health } = useQuery({
    queryKey: ['admin-health'],
    queryFn: adminApi.health,
    enabled: isAdmin,
  })

  const { data: providers = [] } = useQuery({
    queryKey: ['providers'],
    queryFn: providersApi.list,
    enabled: isAdmin,
  })

  const settingsDraft: Partial<AdminSettings> = { ...settings, ...settingsEdits }

  const createUserMutation = useMutation({
    mutationFn: () => adminApi.createUser(newUser),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
      setCreateOpen(false)
      setNewUser({ email: '', username: '', password: '', role: 'user' })
      pushToast('User account created.', 'success')
    },
    onError: (err: unknown) => {
      setCreateError(err instanceof Error ? err.message : 'Failed to create user.')
    },
  })

  const updateUserMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: { is_active?: boolean; role?: UserRole } }) =>
      adminApi.updateUser(id, data),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
      pushToast('User updated.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to update user.', 'error')
    },
  })

  const resetPasswordMutation = useMutation({
    mutationFn: ({ id, password }: { id: string; password: string }) =>
      adminApi.resetPassword(id, { new_password: password }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
      setResetTarget(null)
      setTempPassword('')
      pushToast('Password reset. User will be required to change it on next login.', 'success')
    },
    onError: (err: unknown) => {
      setResetError(err instanceof Error ? err.message : 'Password reset failed.')
    },
  })

  const saveSettingsMutation = useMutation({
    mutationFn: () => {
      const apiKeyRaw =
        typeof settingsEdits.web_search_api_key === 'string'
          ? settingsEdits.web_search_api_key.trim()
          : ''
      const payload: Partial<AdminSettings> = {
        allow_registration: Boolean(settingsDraft.allow_registration),
        max_upload_bytes: Number(settingsDraft.max_upload_bytes ?? 26214400),
        allow_user_local_providers: Boolean(settingsDraft.allow_user_local_providers),
        default_provider_id: settingsDraft.default_provider_id || null,
        default_model_id: settingsDraft.default_model_id || null,
        web_search_backend: (settingsDraft.web_search_backend ?? 'none') as WebSearchBackend,
        web_search_base_url: settingsDraft.web_search_base_url?.trim() || null,
        sandbox_cpu_limit:
          settingsDraft.sandbox_cpu_limit !== undefined && settingsDraft.sandbox_cpu_limit !== null
            ? Number(settingsDraft.sandbox_cpu_limit)
            : null,
        sandbox_memory_mb:
          settingsDraft.sandbox_memory_mb !== undefined && settingsDraft.sandbox_memory_mb !== null
            ? Number(settingsDraft.sandbox_memory_mb)
            : null,
        sandbox_timeout_seconds:
          settingsDraft.sandbox_timeout_seconds !== undefined &&
          settingsDraft.sandbox_timeout_seconds !== null
            ? Number(settingsDraft.sandbox_timeout_seconds)
            : null,
        memory_injection_budget:
          settingsDraft.memory_injection_budget !== undefined &&
          settingsDraft.memory_injection_budget !== null
            ? Number(settingsDraft.memory_injection_budget)
            : null,
      }
      if (apiKeyRaw) {
        payload.web_search_api_key = apiKeyRaw
      }
      return adminApi.updateSettings(payload)
    },
    onSuccess: () => {
      setSettingsEdits({})
      void queryClient.invalidateQueries({ queryKey: ['admin-settings'] })
      pushToast('Server settings saved.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to save settings.', 'error')
    },
  })

  if (!isAdmin) {
    return <Navigate to="/" replace />
  }

  const handleCreateSubmit = (e: FormEvent) => {
    e.preventDefault()
    setCreateError(null)
    if (newUser.password.length < 8) {
      setCreateError('Temporary password must be at least 8 characters.')
      return
    }
    createUserMutation.mutate()
  }

  const handleResetSubmit = (e: FormEvent) => {
    e.preventDefault()
    setResetError(null)
    if (tempPassword.length < 8) {
      setResetError('Temporary password must be at least 8 characters.')
      return
    }
    if (!resetTarget) return
    resetPasswordMutation.mutate({ id: resetTarget.id, password: tempPassword })
  }

  return (
    <AppShell
      title="Admin Console"
      headerActions={
        <Button size="sm" variant="primary" onClick={() => setCreateOpen(true)}>
          <Plus className="h-3.5 w-3.5" />
          New User
        </Button>
      }
    >
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-5xl space-y-6">
          {/* Health overview */}
          {health && (
            <section className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                <Shield className="h-4 w-4 text-indigo-500" />
                System Health
              </h2>
              <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
                  <div className="text-slate-500">Status</div>
                  <div className="mt-1 font-semibold capitalize text-emerald-600 dark:text-emerald-400">
                    {health.status}
                  </div>
                </div>
                {health.db && (
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
                    <div className="text-slate-500">Database</div>
                    <div className="mt-1 font-semibold">{health.db}</div>
                  </div>
                )}
                {health.redis && (
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
                    <div className="text-slate-500">Redis</div>
                    <div className="mt-1 font-semibold">{health.redis}</div>
                  </div>
                )}
                {health.version && (
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
                    <div className="text-slate-500">Version</div>
                    <div className="mt-1 font-mono font-semibold">{health.version}</div>
                  </div>
                )}
              </div>
            </section>
          )}

          {/* Users table */}
          <section className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h2 className="mb-3 text-sm font-semibold text-slate-900 dark:text-slate-100">
              Users ({users.length})
            </h2>
            {loadingUsers ? (
              <div className="flex justify-center py-6">
                <Spinner />
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[600px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
                      <th className="py-2 pr-3 font-medium">User</th>
                      <th className="py-2 pr-3 font-medium">Role</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                      <th className="py-2 pr-3 font-medium">Last login</th>
                      <th className="py-2 text-right font-medium">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {users.map((u) => (
                      <tr key={u.id}>
                        <td className="py-2.5 pr-3">
                          <div className="font-medium text-slate-900 dark:text-slate-100">
                            {u.username}
                          </div>
                          <div className="text-[11px] text-slate-500 dark:text-slate-400">
                            {u.email}
                          </div>
                        </td>
                        <td className="py-2.5 pr-3">
                          <Select
                            aria-label={`Role for ${u.username}`}
                            value={u.role}
                            disabled={u.id === user.id}
                            onChange={(e) =>
                              updateUserMutation.mutate({
                                id: u.id,
                                data: { role: e.target.value as UserRole },
                              })
                            }
                            className="w-28 py-1 text-xs"
                          >
                            <option value="user">user</option>
                            <option value="admin">admin</option>
                          </Select>
                        </td>
                        <td className="py-2.5 pr-3">
                          <div className="flex flex-wrap gap-1">
                            <Badge tone={u.is_active ? 'emerald' : 'rose'}>
                              {u.is_active ? 'Active' : 'Disabled'}
                            </Badge>
                            {u.must_change_password && <Badge tone="amber">Reset pending</Badge>}
                          </div>
                        </td>
                        <td className="py-2.5 pr-3 text-slate-500 dark:text-slate-400">
                          {formatDateTime(u.last_login_at)}
                        </td>
                        <td className="py-2.5 text-right">
                          <div className="inline-flex items-center gap-1">
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                setResetTarget(u)
                                setTempPassword('')
                                setResetError(null)
                              }}
                              title="Reset password"
                            >
                              <KeyRound className="h-3.5 w-3.5" />
                              Reset
                            </Button>
                            {u.id !== user.id && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() =>
                                  updateUserMutation.mutate({
                                    id: u.id,
                                    data: { is_active: !u.is_active },
                                  })
                                }
                              >
                                {u.is_active ? (
                                  <>
                                    <UserX className="h-3.5 w-3.5 text-rose-500" />
                                    Disable
                                  </>
                                ) : (
                                  <>
                                    <UserCheck className="h-3.5 w-3.5 text-emerald-500" />
                                    Enable
                                  </>
                                )}
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Server Settings */}
          <section className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h2 className="mb-4 text-sm font-semibold text-slate-900 dark:text-slate-100">
              Server Settings
            </h2>
            <div className="space-y-4">
              <label className="flex cursor-pointer items-center justify-between gap-4 rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div>
                  <div className="text-xs font-medium text-slate-900 dark:text-slate-100">
                    Allow public self-registration
                  </div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    When disabled, only admins can create accounts.
                  </div>
                </div>
                <input
                  type="checkbox"
                  checked={Boolean(settingsDraft.allow_registration)}
                  onChange={(e) =>
                    setSettingsEdits((s) => ({ ...s, allow_registration: e.target.checked }))
                  }
                  className="h-4 w-4 accent-indigo-600"
                />
              </label>

              <label className="flex cursor-pointer items-center justify-between gap-4 rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div>
                  <div className="text-xs font-medium text-slate-900 dark:text-slate-100">
                    Allow users to connect local/LAN providers
                  </div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    Permits standard users to target loopback/RFC-1918 addresses (e.g. Ollama).
                  </div>
                </div>
                <input
                  type="checkbox"
                  checked={Boolean(settingsDraft.allow_user_local_providers)}
                  onChange={(e) =>
                    setSettingsEdits((s) => ({
                      ...s,
                      allow_user_local_providers: e.target.checked,
                    }))
                  }
                  className="h-4 w-4 accent-indigo-600"
                />
              </label>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div>
                  <Label htmlFor="settings-max-upload">Max upload size (MB)</Label>
                  <Input
                    id="settings-max-upload"
                    type="number"
                    min={1}
                    max={100}
                    value={Math.round(
                      Number(settingsDraft.max_upload_bytes ?? 26214400) / (1024 * 1024),
                    )}
                    onChange={(e) => {
                      const mb = Math.max(1, Number(e.target.value) || 1)
                      setSettingsEdits((s) => ({
                        ...s,
                        max_upload_bytes: mb * 1024 * 1024,
                      }))
                    }}
                    className="mt-1"
                  />
                </div>
                <div>
                  <Label htmlFor="settings-default-provider">Default provider</Label>
                  <Select
                    id="settings-default-provider"
                    value={settingsDraft.default_provider_id ?? ''}
                    onChange={(e) =>
                      setSettingsEdits((s) => ({
                        ...s,
                        default_provider_id: e.target.value || null,
                      }))
                    }
                    className="mt-1"
                  >
                    <option value="">None</option>
                    {providers.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <Label htmlFor="settings-default-model">Default model ID</Label>
                  <Input
                    id="settings-default-model"
                    value={settingsDraft.default_model_id ?? ''}
                    onChange={(e) =>
                      setSettingsEdits((s) => ({
                        ...s,
                        default_model_id: e.target.value || null,
                      }))
                    }
                    placeholder="gpt-4o"
                    className="mt-1"
                  />
                </div>
              </div>

              {/* Web Search Backend (M2) */}
              <div className="border-t border-slate-200 pt-4 dark:border-slate-800">
                <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Web Search Backend
                </h3>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <Label htmlFor="settings-web-search-backend">Search backend</Label>
                    <Select
                      id="settings-web-search-backend"
                      value={settingsDraft.web_search_backend ?? 'none'}
                      onChange={(e) =>
                        setSettingsEdits((s) => ({
                          ...s,
                          web_search_backend: e.target.value as WebSearchBackend,
                        }))
                      }
                      className="mt-1"
                    >
                      <option value="none">Disabled</option>
                      <option value="searxng">SearXNG</option>
                      <option value="brave">Brave Search</option>
                      <option value="tavily">Tavily</option>
                      <option value="serper">Serper</option>
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="settings-web-search-url">Base URL (SearXNG / custom)</Label>
                    <Input
                      id="settings-web-search-url"
                      value={settingsDraft.web_search_base_url ?? ''}
                      onChange={(e) =>
                        setSettingsEdits((s) => ({
                          ...s,
                          web_search_base_url: e.target.value || null,
                        }))
                      }
                      placeholder="http://searxng:8080"
                      className="mt-1 font-mono text-xs"
                    />
                  </div>
                  <div>
                    <Label htmlFor="settings-web-search-key">API key (write-only)</Label>
                    <Input
                      id="settings-web-search-key"
                      type="password"
                      value={(settingsEdits.web_search_api_key as string | undefined) ?? ''}
                      onChange={(e) =>
                        setSettingsEdits((s) => ({
                          ...s,
                          web_search_api_key: e.target.value,
                        }))
                      }
                      placeholder={
                        settings?.web_search_api_key_hint
                          ? `Saved: ${settings.web_search_api_key_hint}`
                          : 'Enter new API key…'
                      }
                      className="mt-1 font-mono text-xs"
                    />
                    {settings?.web_search_api_key_hint && (
                      <p className="mt-1 text-[10px] text-slate-500 dark:text-slate-400">
                        Current key: <span className="font-mono">{settings.web_search_api_key_hint}</span>
                      </p>
                    )}
                  </div>
                </div>
              </div>

              {/* Sandbox Limits & Memory Budget (M2) */}
              <div className="border-t border-slate-200 pt-4 dark:border-slate-800">
                <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Sandbox Limits &amp; Memory
                </h3>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
                  <div>
                    <Label htmlFor="settings-sandbox-cpu">Sandbox CPU limit</Label>
                    <Input
                      id="settings-sandbox-cpu"
                      type="number"
                      step="0.25"
                      min={0.25}
                      max={16}
                      value={settingsDraft.sandbox_cpu_limit ?? ''}
                      onChange={(e) =>
                        setSettingsEdits((s) => ({
                          ...s,
                          sandbox_cpu_limit: e.target.value === '' ? null : Number(e.target.value),
                        }))
                      }
                      placeholder="1"
                      className="mt-1"
                    />
                  </div>
                  <div>
                    <Label htmlFor="settings-sandbox-memory">Sandbox memory (MB)</Label>
                    <Input
                      id="settings-sandbox-memory"
                      type="number"
                      min={64}
                      max={16384}
                      step={64}
                      value={settingsDraft.sandbox_memory_mb ?? ''}
                      onChange={(e) =>
                        setSettingsEdits((s) => ({
                          ...s,
                          sandbox_memory_mb: e.target.value === '' ? null : Number(e.target.value),
                        }))
                      }
                      placeholder="512"
                      className="mt-1"
                    />
                  </div>
                  <div>
                    <Label htmlFor="settings-sandbox-timeout">Sandbox timeout (s)</Label>
                    <Input
                      id="settings-sandbox-timeout"
                      type="number"
                      min={5}
                      max={600}
                      value={settingsDraft.sandbox_timeout_seconds ?? ''}
                      onChange={(e) =>
                        setSettingsEdits((s) => ({
                          ...s,
                          sandbox_timeout_seconds:
                            e.target.value === '' ? null : Number(e.target.value),
                        }))
                      }
                      placeholder="60"
                      className="mt-1"
                    />
                  </div>
                  <div>
                    <Label htmlFor="settings-memory-budget">Memory injection budget</Label>
                    <Input
                      id="settings-memory-budget"
                      type="number"
                      min={0}
                      max={50000}
                      value={settingsDraft.memory_injection_budget ?? ''}
                      onChange={(e) =>
                        setSettingsEdits((s) => ({
                          ...s,
                          memory_injection_budget:
                            e.target.value === '' ? null : Number(e.target.value),
                        }))
                      }
                      placeholder="10"
                      className="mt-1"
                    />
                  </div>
                </div>
              </div>

              <div className="flex justify-end">
                <Button
                  variant="primary"
                  size="sm"
                  disabled={saveSettingsMutation.isPending}
                  onClick={() => saveSettingsMutation.mutate()}
                >
                  {saveSettingsMutation.isPending ? 'Saving…' : 'Save Settings'}
                </Button>
              </div>
            </div>
          </section>
        </div>
      </div>

      {/* Create User Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create User"
        description="The new user can sign in immediately with these credentials."
      >
        <form onSubmit={handleCreateSubmit} className="space-y-4">
          <div>
            <Label htmlFor="admin-user-email">Email</Label>
            <Input
              id="admin-user-email"
              type="email"
              required
              value={newUser.email}
              onChange={(e) => setNewUser((u) => ({ ...u, email: e.target.value }))}
              className="mt-1"
            />
          </div>
          <div>
            <Label htmlFor="admin-user-username">Username</Label>
            <Input
              id="admin-user-username"
              required
              value={newUser.username}
              onChange={(e) => setNewUser((u) => ({ ...u, username: e.target.value }))}
              className="mt-1"
            />
          </div>
          <div>
            <Label htmlFor="admin-user-password">Password (min 8 chars)</Label>
            <Input
              id="admin-user-password"
              type="password"
              required
              minLength={8}
              value={newUser.password}
              onChange={(e) => setNewUser((u) => ({ ...u, password: e.target.value }))}
              className="mt-1"
            />
          </div>
          <div>
            <Label htmlFor="admin-user-role">Role</Label>
            <Select
              id="admin-user-role"
              value={newUser.role}
              onChange={(e) =>
                setNewUser((u) => ({ ...u, role: e.target.value as UserRole }))
              }
              className="mt-1"
            >
              <option value="user">User</option>
              <option value="admin">Admin</option>
            </Select>
          </div>
          <FieldError message={createError} />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={createUserMutation.isPending}>
              {createUserMutation.isPending ? 'Creating…' : 'Create User'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Reset Password Modal */}
      <Modal
        open={Boolean(resetTarget)}
        onClose={() => setResetTarget(null)}
        title={resetTarget ? `Reset password for ${resetTarget.username}` : 'Reset password'}
        description="Existing refresh sessions are revoked and the user must change this temporary password on next login."
      >
        <form onSubmit={handleResetSubmit} className="space-y-4">
          <div>
            <Label htmlFor="reset-temp-pw">Temporary password (min 8 chars)</Label>
            <Input
              id="reset-temp-pw"
              type="password"
              required
              minLength={8}
              value={tempPassword}
              onChange={(e) => setTempPassword(e.target.value)}
              className="mt-1"
            />
          </div>
          <FieldError message={resetError} />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setResetTarget(null)}>
              Cancel
            </Button>
            <Button type="submit" variant="danger" disabled={resetPasswordMutation.isPending}>
              {resetPasswordMutation.isPending ? 'Resetting…' : 'Reset Password'}
            </Button>
          </div>
        </form>
      </Modal>
    </AppShell>
  )
}
