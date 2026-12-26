import type { FormEvent } from 'react'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  CheckCircle2,
  Cpu,
  Globe,
  KeyRound,
  Lock,
  Pencil,
  Plus,
  Trash2,
  XCircle,
} from 'lucide-react'
import { providersApi } from '../../api/endpoints'
import type {
  LLMProvider,
  ProviderCreateInput,
  ProviderScope,
  ProviderTestResult,
  ProviderType,
} from '../../types/api'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import { PROVIDER_META } from '../../lib/models'
import { AppShell } from '../../components/layout/AppShell'
import { Button } from '../../components/ui/Button'
import { Badge } from '../../components/ui/Badge'
import { FieldError, Input, Label, Select } from '../../components/ui/Input'
import { Modal } from '../../components/ui/Modal'
import { Spinner } from '../../components/ui/Spinner'

interface ProviderFormState {
  name: string
  type: ProviderType
  base_url: string
  api_key: string
  scope: ProviderScope
  is_enabled: boolean
}

const emptyForm: ProviderFormState = {
  name: '',
  type: 'openai',
  base_url: '',
  api_key: '',
  scope: 'personal',
  is_enabled: true,
}

export function ProvidersPage() {
  const queryClient = useQueryClient()
  const user = useAuthStore((s) => s.user)
  const pushToast = useUiStore((s) => s.pushToast)
  const isAdmin = user?.role === 'admin'

  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<LLMProvider | null>(null)
  const [form, setForm] = useState<ProviderFormState>(emptyForm)
  const [formError, setFormError] = useState<string | null>(null)
  const [unsavedTest, setUnsavedTest] = useState<ProviderTestResult | null>(null)
  const [testingUnsaved, setTestingUnsaved] = useState(false)
  const [testResults, setTestResults] = useState<Record<string, ProviderTestResult>>({})
  const [testingId, setTestingId] = useState<string | null>(null)

  const { data: providers = [], isLoading } = useQuery({
    queryKey: ['providers'],
    queryFn: providersApi.list,
  })

  const openCreate = () => {
    setEditing(null)
    setForm({
      ...emptyForm,
      scope: isAdmin ? 'server' : 'personal',
    })
    setFormError(null)
    setUnsavedTest(null)
    setFormOpen(true)
  }

  const openEdit = (p: LLMProvider) => {
    setEditing(p)
    setForm({
      name: p.name,
      type: p.type,
      base_url: p.base_url ?? '',
      api_key: '',
      scope: p.owner_user_id === null ? 'server' : 'personal',
      is_enabled: p.is_enabled,
    })
    setFormError(null)
    setUnsavedTest(null)
    setFormOpen(true)
  }

  const saveMutation = useMutation({
    mutationFn: () => {
      if (editing) {
        return providersApi.update(editing.id, {
          name: form.name.trim(),
          type: form.type,
          base_url: form.base_url.trim() || null,
          // Omit api_key if blank so existing encrypted key is preserved (§5.3)
          ...(form.api_key.trim() ? { api_key: form.api_key.trim() } : {}),
          is_enabled: form.is_enabled,
        })
      }
      const payload: ProviderCreateInput = {
        name: form.name.trim(),
        type: form.type,
        base_url: form.base_url.trim() || null,
        api_key: form.api_key.trim() || null,
        scope: isAdmin ? form.scope : 'personal',
        is_enabled: form.is_enabled,
      }
      return providersApi.create(payload)
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['providers'] })
      setFormOpen(false)
      pushToast(editing ? 'Provider updated.' : 'Provider added.', 'success')
    },
    onError: (err: unknown) => {
      setFormError(err instanceof Error ? err.message : 'Failed to save provider.')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => providersApi.delete(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['providers'] })
      pushToast('Provider deleted.', 'info')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to delete provider.', 'error')
    },
  })

  const handleTestSaved = async (providerId: string) => {
    setTestingId(providerId)
    try {
      const result = await providersApi.testSaved(providerId)
      setTestResults((prev) => ({ ...prev, [providerId]: result }))
      if (result.ok) {
        void queryClient.invalidateQueries({ queryKey: ['provider-models', providerId] })
      }
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [providerId]: {
          ok: false,
          error: err instanceof Error ? err.message : 'Connection test failed.',
        },
      }))
    } finally {
      setTestingId(null)
    }
  }

  const handleTestUnsaved = async () => {
    setTestingUnsaved(true)
    setUnsavedTest(null)
    try {
      const result = await providersApi.testUnsaved({
        name: form.name.trim() || 'Test provider',
        type: form.type,
        base_url: form.base_url.trim() || null,
        api_key: form.api_key.trim() || null,
        scope: isAdmin ? form.scope : 'personal',
      })
      setUnsavedTest(result)
    } catch (err) {
      setUnsavedTest({
        ok: false,
        error: err instanceof Error ? err.message : 'Connection test failed.',
      })
    } finally {
      setTestingUnsaved(false)
    }
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    const meta = PROVIDER_META[form.type]
    if (!form.name.trim()) {
      setFormError('Provider name is required.')
      return
    }
    if (meta.requiresBaseUrl && !form.base_url.trim()) {
      setFormError(`Base URL is required for ${meta.label}.`)
      return
    }
    saveMutation.mutate()
  }

  const canMutate = (p: LLMProvider) => p.owner_user_id === user?.id || (p.owner_user_id === null && isAdmin)
  const meta = PROVIDER_META[form.type]

  return (
    <AppShell
      title="LLM Providers"
      headerActions={
        <Button size="sm" variant="primary" onClick={openCreate}>
          <Plus className="h-3.5 w-3.5" />
          Add Provider
        </Button>
      }
    >
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-5xl space-y-4">
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Configure cloud APIs (OpenAI, Anthropic, xAI) and local model servers (Ollama, vLLM,
            LM Studio, or any OpenAI-compatible endpoint). API keys are encrypted at rest and never
            returned in full.
          </p>

          {isLoading ? (
            <div className="flex justify-center py-12">
              <Spinner label="Loading providers…" />
            </div>
          ) : providers.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center dark:border-slate-700">
              <Cpu className="mx-auto h-8 w-8 text-slate-400" />
              <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                No LLM providers configured yet.
              </p>
              <Button variant="primary" size="sm" className="mt-4" onClick={openCreate}>
                Add your first provider
              </Button>
            </div>
          ) : (
            <div className="space-y-3">
              {providers.map((p) => {
                const isServer = p.owner_user_id === null
                const mutable = canMutate(p)
                const test = testResults[p.id]
                return (
                  <div
                    key={p.id}
                    className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                            {p.name}
                          </h3>
                          <Badge tone="indigo">{PROVIDER_META[p.type]?.label ?? p.type}</Badge>
                          <Badge tone={isServer ? 'sky' : 'slate'}>
                            {isServer ? (
                              <>
                                <Globe className="h-3 w-3" /> Server-wide
                              </>
                            ) : (
                              <>
                                <Lock className="h-3 w-3" /> Personal
                              </>
                            )}
                          </Badge>
                          {!p.is_enabled && <Badge tone="amber">Disabled</Badge>}
                        </div>
                        <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
                          <span className="font-mono">
                            {p.base_url || PROVIDER_META[p.type]?.defaultBaseUrl}
                          </span>
                          <span className="inline-flex items-center gap-1 font-mono">
                            <KeyRound className="h-3 w-3" />
                            {p.api_key_hint || (p.has_api_key ? '••••••••' : 'No API key')}
                          </span>
                        </div>
                      </div>

                      <div className="flex shrink-0 flex-wrap items-center gap-2">
                        <Button
                          size="sm"
                          variant="secondary"
                          disabled={testingId === p.id}
                          onClick={() => void handleTestSaved(p.id)}
                        >
                          <Activity className="h-3.5 w-3.5" />
                          {testingId === p.id ? 'Testing…' : 'Test Connection'}
                        </Button>
                        {mutable && (
                          <>
                            <Button size="sm" variant="ghost" onClick={() => openEdit(p)}>
                              <Pencil className="h-3.5 w-3.5" />
                              Edit
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              className="text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-950/60"
                              onClick={() => {
                                if (window.confirm(`Delete provider "${p.name}"?`)) {
                                  deleteMutation.mutate(p.id)
                                }
                              }}
                              aria-label={`Delete ${p.name}`}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                          </>
                        )}
                      </div>
                    </div>

                    {test && (
                      <div
                        role={test.ok ? 'status' : 'alert'}
                        className={`mt-3 rounded-xl border px-3 py-2 text-xs ${
                          test.ok
                            ? 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-200'
                            : 'border-rose-200 bg-rose-50 text-rose-900 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-200'
                        }`}
                      >
                        <div className="flex items-center gap-1.5 font-medium">
                          {test.ok ? (
                            <>
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              Connected
                              {typeof test.latency_ms === 'number' ? ` (${test.latency_ms} ms)` : ''}
                              {test.models ? ` · ${test.models.length} model(s)` : ''}
                            </>
                          ) : (
                            <>
                              <XCircle className="h-3.5 w-3.5" />
                              {test.error || 'Connection failed'}
                            </>
                          )}
                        </div>
                        {test.ok && test.models && test.models.length > 0 && (
                          <div className="mt-2 flex flex-wrap gap-1">
                            {test.models.slice(0, 20).map((m) => (
                              <span
                                key={m.id}
                                className="rounded bg-white/80 px-1.5 py-0.5 font-mono text-[10px] text-emerald-900 dark:bg-slate-900/70 dark:text-emerald-200"
                              >
                                {m.id}
                              </span>
                            ))}
                            {test.models.length > 20 && (
                              <span className="px-1 text-[10px] opacity-80">
                                +{test.models.length - 20} more
                              </span>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Add / Edit Provider Modal */}
      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editing ? `Edit ${editing.name}` : 'Add LLM Provider'}
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="prov-name">Display name</Label>
              <Input
                id="prov-name"
                required
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                placeholder="OpenAI Production"
                className="mt-1"
              />
            </div>
            <div>
              <Label htmlFor="prov-type">Provider type</Label>
              <Select
                id="prov-type"
                value={form.type}
                onChange={(e) =>
                  setForm((f) => ({ ...f, type: e.target.value as ProviderType }))
                }
                className="mt-1"
              >
                {(Object.keys(PROVIDER_META) as ProviderType[]).map((t) => (
                  <option key={t} value={t}>
                    {PROVIDER_META[t].label}
                  </option>
                ))}
              </Select>
            </div>
          </div>

          <div>
            <Label htmlFor="prov-base-url">
              Base URL {meta.requiresBaseUrl ? '(required)' : '(optional override)'}
            </Label>
            <Input
              id="prov-base-url"
              type="url"
              required={meta.requiresBaseUrl}
              value={form.base_url}
              onChange={(e) => setForm((f) => ({ ...f, base_url: e.target.value }))}
              placeholder={meta.defaultBaseUrl}
              className="mt-1 font-mono text-xs"
            />
          </div>

          <div>
            <Label htmlFor="prov-api-key">
              API Key{' '}
              {editing
                ? '(leave blank to keep stored key)'
                : meta.requiresApiKey
                  ? ''
                  : '(optional)'}
            </Label>
            <Input
              id="prov-api-key"
              type="password"
              autoComplete="off"
              value={form.api_key}
              onChange={(e) => setForm((f) => ({ ...f, api_key: e.target.value }))}
              placeholder={editing?.api_key_hint || 'sk-…'}
              className="mt-1 font-mono text-xs"
            />
          </div>

          {!editing && isAdmin && (
            <div>
              <Label htmlFor="prov-scope">Visibility scope</Label>
              <Select
                id="prov-scope"
                value={form.scope}
                onChange={(e) =>
                  setForm((f) => ({ ...f, scope: e.target.value as ProviderScope }))
                }
                className="mt-1"
              >
                <option value="server">Server-wide (visible to all users)</option>
                <option value="personal">Personal (only me)</option>
              </Select>
            </div>
          )}

          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-700 dark:text-slate-200">
            <input
              type="checkbox"
              checked={form.is_enabled}
              onChange={(e) => setForm((f) => ({ ...f, is_enabled: e.target.checked }))}
              className="rounded accent-indigo-600"
            />
            Enabled
          </label>

          {unsavedTest && (
            <div
              role={unsavedTest.ok ? 'status' : 'alert'}
              className={`rounded-xl border px-3 py-2 text-xs ${
                unsavedTest.ok
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-200'
                  : 'border-rose-200 bg-rose-50 text-rose-900 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-200'
              }`}
            >
              {unsavedTest.ok
                ? `Connection succeeded (${unsavedTest.models?.length ?? 0} models found)`
                : unsavedTest.error || 'Connection test failed.'}
            </div>
          )}

          <FieldError message={formError} />

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
            <Button
              size="sm"
              variant="secondary"
              disabled={testingUnsaved}
              onClick={() => void handleTestUnsaved()}
            >
              <Activity className="h-3.5 w-3.5" />
              {testingUnsaved ? 'Testing…' : 'Test Connection'}
            </Button>
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => setFormOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" disabled={saveMutation.isPending}>
                {saveMutation.isPending ? 'Saving…' : editing ? 'Save' : 'Add provider'}
              </Button>
            </div>
          </div>
        </form>
      </Modal>
    </AppShell>
  )
}
