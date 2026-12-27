import type { FormEvent } from 'react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Bot as BotIcon,
  Copy,
  MessageSquare,
  Pencil,
  Plus,
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import { botsApi, conversationsApi, mcpApi, providersApi } from '../../api/endpoints'
import type { Bot, BotCreateInput, ExecutionPolicy } from '../../types/api'
import { useUiStore } from '../../stores/uiStore'
import { AppShell } from '../../components/layout/AppShell'
import { Button } from '../../components/ui/Button'
import { Badge } from '../../components/ui/Badge'
import { FieldError, Input, Label, Select, Textarea } from '../../components/ui/Input'
import { Modal } from '../../components/ui/Modal'
import { Spinner } from '../../components/ui/Spinner'
import { BotAvatar } from '../../components/common/BotAvatar'

interface BotFormState {
  name: string
  description: string
  avatar_icon: string
  system_prompt: string
  provider_id: string
  model_id: string
  temperature: number
  execution_policy: ExecutionPolicy
  memory: boolean
  shell: boolean
  web_search: boolean
  delegation: boolean
  delegation_allowed_bot_ids: string[]
  mcp_server_ids: string[]
}

const emptyForm: BotFormState = {
  name: '',
  description: '',
  avatar_icon: '🤖',
  system_prompt: 'You are a helpful AI assistant.',
  provider_id: '',
  model_id: '',
  temperature: 0.7,
  execution_policy: 'safe_reads_auto',
  memory: false,
  shell: false,
  web_search: false,
  delegation: false,
  delegation_allowed_bot_ids: [],
  mcp_server_ids: [],
}

export function BotsPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const [formOpen, setFormOpen] = useState(false)
  const [editingBot, setEditingBot] = useState<Bot | null>(null)
  const [form, setForm] = useState<BotFormState>(emptyForm)
  const [formError, setFormError] = useState<string | null>(null)

  const [deleteTarget, setDeleteTarget] = useState<Bot | null>(null)
  // Default to Archive per §13 ruling #2
  const [deleteMode, setDeleteMode] = useState<'archive' | 'delete'>('archive')

  const { data: bots = [], isLoading } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })

  const { data: providers = [] } = useQuery({
    queryKey: ['providers'],
    queryFn: providersApi.list,
  })

  const { data: models = [] } = useQuery({
    queryKey: ['provider-models', form.provider_id],
    queryFn: () => providersApi.listModels(form.provider_id),
    enabled: formOpen && Boolean(form.provider_id),
  })

  const { data: mcpServers = [] } = useQuery({
    queryKey: ['mcp-servers'],
    queryFn: mcpApi.listServers,
    enabled: formOpen,
    retry: false,
  })

  const openCreate = () => {
    setEditingBot(null)
    setForm({
      ...emptyForm,
      provider_id: providers[0]?.id ?? '',
    })
    setFormError(null)
    setFormOpen(true)
  }

  const openEdit = (bot: Bot) => {
    setEditingBot(bot)
    setForm({
      name: bot.name,
      description: bot.description ?? '',
      avatar_icon: bot.avatar_icon ?? '🤖',
      system_prompt: bot.system_prompt ?? '',
      provider_id: bot.provider_id ?? '',
      model_id: bot.model_id ?? '',
      temperature: bot.temperature ?? 0.7,
      execution_policy: bot.execution_policy ?? 'safe_reads_auto',
      memory: Boolean(bot.enabled_tools?.memory),
      shell: Boolean(bot.enabled_tools?.shell),
      web_search: Boolean(bot.enabled_tools?.web_search),
      delegation: Boolean(bot.enabled_tools?.delegation),
      delegation_allowed_bot_ids: Array.isArray(bot.enabled_tools?.delegation_allowed_bot_ids)
        ? bot.enabled_tools.delegation_allowed_bot_ids.filter((id) => id !== bot.id)
        : [],
      mcp_server_ids: Array.isArray(bot.enabled_tools?.mcp_server_ids)
        ? [...bot.enabled_tools.mcp_server_ids]
        : [],
    })
    setFormError(null)
    setFormOpen(true)
  }

  const saveMutation = useMutation({
    mutationFn: (payload: BotCreateInput) =>
      editingBot ? botsApi.update(editingBot.id, payload) : botsApi.create(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['bots'] })
      setFormOpen(false)
      pushToast(editingBot ? 'Bot updated.' : 'Bot created.', 'success')
    },
    onError: (err: unknown) => {
      setFormError(err instanceof Error ? err.message : 'Failed to save bot.')
    },
  })

  const duplicateMutation = useMutation({
    mutationFn: (botId: string) => botsApi.duplicate(botId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['bots'] })
      pushToast('Bot duplicated.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to duplicate bot.', 'error')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: ({ id, mode }: { id: string; mode: 'archive' | 'delete' }) =>
      botsApi.delete(id, mode),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['bots'] })
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
      setDeleteTarget(null)
      pushToast(
        deleteMode === 'archive'
          ? 'Bot deleted. Conversations archived.'
          : 'Bot and its conversations deleted.',
        'info',
      )
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to delete bot.', 'error')
    },
  })

  const startChatMutation = useMutation({
    mutationFn: (botId: string) => conversationsApi.create({ bot_id: botId }),
    onSuccess: (convo) => {
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
      navigate(`/c/${convo.id}`)
    },
  })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    if (!form.name.trim()) {
      setFormError('Bot name is required.')
      return
    }
    saveMutation.mutate({
      name: form.name.trim(),
      description: form.description.trim() || null,
      avatar_icon: form.avatar_icon.trim() || null,
      system_prompt: form.system_prompt,
      provider_id: form.provider_id || null,
      model_id: form.model_id.trim() || null,
      temperature: Number(form.temperature),
      execution_policy: form.execution_policy,
      enabled_tools: {
        memory: form.memory,
        shell: form.shell,
        web_search: form.web_search,
        delegation: form.delegation,
        delegation_allowed_bot_ids: editingBot
          ? form.delegation_allowed_bot_ids.filter((id) => id !== editingBot.id)
          : form.delegation_allowed_bot_ids,
        mcp_server_ids: form.mcp_server_ids,
      },
    })
  }

  const providerMap = new Map(providers.map((p) => [p.id, p]))

  return (
    <AppShell
      title="Bots"
      headerActions={
        <Button size="sm" variant="primary" onClick={openCreate}>
          <Plus className="h-3.5 w-3.5" />
          New Bot
        </Button>
      }
    >
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-5xl space-y-4">
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Create custom bots with distinct personas, system prompts, models, and tool toggles.
          </p>

          {isLoading ? (
            <div className="flex justify-center py-12">
              <Spinner label="Loading bots…" />
            </div>
          ) : bots.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center dark:border-slate-700">
              <BotIcon className="mx-auto h-8 w-8 text-slate-400" />
              <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">No bots yet.</p>
              <Button variant="primary" size="sm" className="mt-4" onClick={openCreate}>
                Create your first bot
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {bots.map((bot) => {
                const provider = bot.provider_id ? providerMap.get(bot.provider_id) : undefined
                return (
                  <div
                    key={bot.id}
                    className="flex flex-col rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900"
                  >
                    <div className="flex items-start gap-3">
                      <BotAvatar
                        icon={bot.avatar_icon}
                        name={bot.name}
                        className="h-10 w-10 rounded-xl bg-indigo-50 text-lg dark:bg-indigo-950"
                        iconClassName="h-5 w-5 text-indigo-500"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="truncate text-sm font-semibold text-slate-900 dark:text-slate-100">
                            {bot.name}
                          </h3>
                          {bot.is_default && (
                            <span
                              data-testid="default-bot-badge"
                              title="Default bot — manages other bots, groups, and workflows"
                            >
                              <Badge tone="indigo">
                                <ShieldCheck className="h-3 w-3" />
                                Default
                              </Badge>
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 line-clamp-2 text-xs text-slate-500 dark:text-slate-400">
                          {bot.description || 'No description'}
                        </p>
                      </div>
                    </div>

                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {provider && <Badge tone="slate">{provider.name}</Badge>}
                      {bot.model_id && <Badge tone="sky">{bot.model_id}</Badge>}
                      <Badge tone="slate">temp {bot.temperature}</Badge>
                      {bot.enabled_tools?.memory && <Badge tone="emerald">Memory</Badge>}
                      {bot.enabled_tools?.shell && <Badge tone="amber">Shell</Badge>}
                      {bot.enabled_tools?.web_search && <Badge tone="indigo">Web Search</Badge>}
                      {bot.enabled_tools?.delegation && <Badge tone="indigo">Collaboration</Badge>}
                      {(bot.enabled_tools?.mcp_server_ids?.length ?? 0) > 0 && (
                        <Badge tone="sky">
                          MCP ({bot.enabled_tools.mcp_server_ids.length})
                        </Badge>
                      )}
                    </div>

                    <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => startChatMutation.mutate(bot.id)}
                      >
                        <MessageSquare className="h-3.5 w-3.5" />
                        Chat
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => openEdit(bot)}>
                        <Pencil className="h-3.5 w-3.5" />
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => duplicateMutation.mutate(bot.id)}
                      >
                        <Copy className="h-3.5 w-3.5" />
                        Duplicate
                      </Button>
                      {!bot.is_default && (
                        <Button
                          size="sm"
                          variant="ghost"
                          className="ml-auto text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-950/60"
                          onClick={() => {
                            setDeleteTarget(bot)
                            setDeleteMode('archive')
                          }}
                          aria-label={`Delete ${bot.name}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          Delete
                        </Button>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Create / Edit Bot Modal */}
      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editingBot ? `Edit ${editingBot.name}` : 'Create Bot'}
        maxWidthClass="max-w-xl"
      >
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-[4rem_1fr] gap-3">
            <div>
              <Label htmlFor="bot-icon">Icon</Label>
              <Input
                id="bot-icon"
                value={form.avatar_icon}
                onChange={(e) => setForm((f) => ({ ...f, avatar_icon: e.target.value }))}
                className="mt-1 text-center"
                maxLength={4}
              />
            </div>
            <div>
              <Label htmlFor="bot-name">Name</Label>
              <Input
                id="bot-name"
                required
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                placeholder="Coding Assistant"
                className="mt-1"
              />
            </div>
          </div>

          <div>
            <Label htmlFor="bot-description">Description</Label>
            <Input
              id="bot-description"
              value={form.description}
              onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
              placeholder="Helps with architecture, code reviews, and debugging"
              className="mt-1"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="bot-provider">LLM Provider</Label>
              <Select
                id="bot-provider"
                value={form.provider_id}
                onChange={(e) =>
                  setForm((f) => ({ ...f, provider_id: e.target.value, model_id: '' }))
                }
                className="mt-1"
              >
                <option value="">Server default</option>
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.type})
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label htmlFor="bot-model">Model ID</Label>
              {models.length > 0 ? (
                <Select
                  id="bot-model"
                  value={form.model_id}
                  onChange={(e) => setForm((f) => ({ ...f, model_id: e.target.value }))}
                  className="mt-1"
                >
                  <option value="">Select model…</option>
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name || m.id}
                    </option>
                  ))}
                </Select>
              ) : (
                <Input
                  id="bot-model"
                  value={form.model_id}
                  onChange={(e) => setForm((f) => ({ ...f, model_id: e.target.value }))}
                  placeholder="gpt-4o, claude-sonnet-4, llama3.2"
                  className="mt-1"
                />
              )}
            </div>
          </div>

          <div>
            <Label htmlFor="bot-prompt">System Prompt</Label>
            <Textarea
              id="bot-prompt"
              rows={4}
              value={form.system_prompt}
              onChange={(e) => setForm((f) => ({ ...f, system_prompt: e.target.value }))}
              className="mt-1"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="bot-temp">
                Temperature: <span className="font-mono">{form.temperature.toFixed(1)}</span>
              </Label>
              <input
                id="bot-temp"
                type="range"
                min={0}
                max={2}
                step={0.1}
                value={form.temperature}
                onChange={(e) =>
                  setForm((f) => ({ ...f, temperature: parseFloat(e.target.value) }))
                }
                className="mt-2 w-full accent-indigo-600"
              />
            </div>
            <div>
              <Label htmlFor="bot-policy">Execution Policy</Label>
              <Select
                id="bot-policy"
                value={form.execution_policy}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    execution_policy: e.target.value as ExecutionPolicy,
                  }))
                }
                className="mt-1"
              >
                <option value="safe_reads_auto">Auto-approve safe reads</option>
                <option value="approve_every">Approve every command</option>
                <option value="auto_all">Auto-approve all</option>
              </Select>
            </div>
          </div>

          <fieldset className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <legend className="px-1 text-xs font-medium text-slate-600 dark:text-slate-300">
              Enabled tools
            </legend>
            <div className="mt-1 grid grid-cols-1 gap-2 sm:grid-cols-3">
              {(
                [
                  ['memory', 'Persistent memory'],
                  ['shell', 'Shell & sandbox'],
                  ['web_search', 'Web search & fetch'],
                ] as const
              ).map(([key, label]) => (
                <label
                  key={key}
                  className="flex cursor-pointer items-center gap-2 text-xs text-slate-700 dark:text-slate-200"
                >
                  <input
                    type="checkbox"
                    checked={form[key]}
                    onChange={(e) =>
                      setForm((f) => ({ ...f, [key]: e.target.checked }))
                    }
                    className="rounded accent-indigo-600"
                  />
                  {label}
                </label>
              ))}
            </div>
          </fieldset>

          {form.execution_policy === 'auto_all' && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
              <span>
                <strong>Warning:</strong> Auto-approve all lets this bot run shell commands and
                write files without asking for your confirmation. Use only for trusted workflows.
              </span>
            </div>
          )}

          <fieldset className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <legend className="px-1 text-xs font-medium text-slate-600 dark:text-slate-300">
              Bot-to-Bot Collaboration
            </legend>
            <label className="mt-1 flex cursor-pointer items-start gap-2 text-xs text-slate-700 dark:text-slate-200">
              <input
                type="checkbox"
                checked={form.delegation}
                onChange={(e) =>
                  setForm((f) => ({ ...f, delegation: e.target.checked }))
                }
                className="mt-0.5 rounded accent-indigo-600"
              />
              <span>
                <span className="font-medium">Enable bot-to-bot delegation</span>
                <span className="block text-[11px] text-slate-500 dark:text-slate-400">
                  Exposes <code className="font-mono">delegate_to_bot</code> and{' '}
                  <code className="font-mono">list_collaborator_bots</code> for collaborating with
                  your other bots.
                </span>
              </span>
            </label>

            {form.delegation && (
              <div className="mt-3 border-t border-slate-100 pt-2.5 dark:border-slate-800">
                <div className="mb-1.5 flex items-center justify-between gap-2">
                  <span className="text-[11px] font-medium text-slate-600 dark:text-slate-300">
                    Allowed target bots (optional)
                  </span>
                  <span className="text-[10px] text-slate-500 dark:text-slate-400">
                    {form.delegation_allowed_bot_ids.length === 0
                      ? 'All other own bots allowed'
                      : `${form.delegation_allowed_bot_ids.length} selected`}
                  </span>
                </div>
                <p className="mb-2 text-[11px] text-slate-500 dark:text-slate-400">
                  Leave empty to allow delegating to any of your other bots, or select specific
                  bots to restrict delegation.
                </p>
                {bots.filter((b) => b.id !== editingBot?.id).length === 0 ? (
                  <p className="text-[11px] italic text-slate-400">
                    No other bots available yet.
                  </p>
                ) : (
                  <div className="grid max-h-36 grid-cols-1 gap-1.5 overflow-y-auto sm:grid-cols-2">
                    {bots
                      .filter((b) => b.id !== editingBot?.id)
                      .map((otherBot) => {
                        const checked = form.delegation_allowed_bot_ids.includes(otherBot.id)
                        return (
                          <label
                            key={otherBot.id}
                            className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800/60"
                          >
                            <input
                              type="checkbox"
                              aria-label={otherBot.name}
                              checked={checked}
                              onChange={(e) => {
                                setForm((f) => ({
                                  ...f,
                                  delegation_allowed_bot_ids: e.target.checked
                                    ? [...f.delegation_allowed_bot_ids, otherBot.id]
                                    : f.delegation_allowed_bot_ids.filter(
                                        (id) => id !== otherBot.id,
                                      ),
                                }))
                              }}
                              className="rounded accent-indigo-600"
                            />
                            <BotAvatar
                              icon={otherBot.avatar_icon}
                              name={otherBot.name}
                              className="h-5 w-5 rounded-md bg-slate-100 text-[10px] dark:bg-slate-800"
                              iconClassName="h-3 w-3"
                            />
                            <span className="truncate">{otherBot.name}</span>
                          </label>
                        )
                      })}
                  </div>
                )}
              </div>
            )}
          </fieldset>

          <fieldset className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <div className="flex items-center justify-between px-1">
              <legend className="text-xs font-medium text-slate-600 dark:text-slate-300">
                MCP Servers
              </legend>
              <Link
                to="/mcp"
                onClick={() => setFormOpen(false)}
                className="text-[11px] font-medium text-indigo-600 hover:underline dark:text-indigo-400"
              >
                Manage MCP
              </Link>
            </div>
            {mcpServers.length === 0 ? (
              <p className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                No MCP servers registered yet.
              </p>
            ) : (
              <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {mcpServers.map((server) => {
                  const checked = form.mcp_server_ids.includes(server.id)
                  return (
                    <label
                      key={server.id}
                      className="flex cursor-pointer items-center justify-between gap-2 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800/60"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) => {
                            setForm((f) => ({
                              ...f,
                              mcp_server_ids: e.target.checked
                                ? [...f.mcp_server_ids, server.id]
                                : f.mcp_server_ids.filter((id) => id !== server.id),
                            }))
                          }}
                          className="rounded accent-indigo-600"
                        />
                        <span className="truncate">{server.name}</span>
                      </span>
                      <Badge tone="slate" className="shrink-0 text-[10px]">
                        {server.tool_count ?? 0} tools
                      </Badge>
                    </label>
                  )
                })}
              </div>
            )}
          </fieldset>

          <FieldError message={formError} />

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setFormOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={saveMutation.isPending}>
              {saveMutation.isPending ? 'Saving…' : editingBot ? 'Save changes' : 'Create bot'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Delete Bot Confirmation Modal — defaults to Archive per §13 */}
      <Modal
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title={deleteTarget ? `Delete "${deleteTarget.name}"?` : 'Delete bot'}
        description="Choose what to do with this bot's conversations."
      >
        <div className="space-y-4">
          <fieldset className="space-y-2">
            <legend className="sr-only">Conversation handling</legend>
            <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-200 p-3 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800/60">
              <input
                type="radio"
                name="delete-mode"
                value="archive"
                checked={deleteMode === 'archive'}
                onChange={() => setDeleteMode('archive')}
                className="mt-0.5 accent-indigo-600"
              />
              <div>
                <div className="text-sm font-medium text-slate-900 dark:text-slate-100">
                  Archive conversations (recommended)
                </div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  Keep chat history readable under Archived conversations.
                </div>
              </div>
            </label>
            <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-200 p-3 hover:bg-rose-50/50 dark:border-slate-700 dark:hover:bg-rose-950/30">
              <input
                type="radio"
                name="delete-mode"
                value="delete"
                checked={deleteMode === 'delete'}
                onChange={() => setDeleteMode('delete')}
                className="mt-0.5 accent-rose-600"
              />
              <div>
                <div className="text-sm font-medium text-rose-700 dark:text-rose-400">
                  Delete conversations permanently
                </div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  Removes this bot and permanently deletes all of its messages.
                </div>
              </div>
            </label>
          </fieldset>

          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setDeleteTarget(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              disabled={deleteMutation.isPending}
              onClick={() => {
                if (!deleteTarget) return
                deleteMutation.mutate({ id: deleteTarget.id, mode: deleteMode })
              }}
            >
              {deleteMutation.isPending
                ? 'Deleting…'
                : deleteMode === 'archive'
                  ? 'Delete bot & archive chats'
                  : 'Delete bot & all chats'}
            </Button>
          </div>
        </div>
      </Modal>
    </AppShell>
  )
}
