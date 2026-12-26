import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Globe,
  KeyRound,
  Loader2,
  Pencil,
  Plug,
  Plus,
  RefreshCw,
  Terminal,
  Trash2,
  User as UserIcon,
  Wrench,
  X,
} from 'lucide-react'
import { mcpApi } from '../../api/endpoints'
import type {
  McpScope,
  McpServer,
  McpServerCreateInput,
  McpServerUpdateInput,
  McpTransport,
} from '../../types/api'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import { formatDateTime, safeJsonStringify } from '../../lib/format'
import { AppShell } from '../../components/layout/AppShell'
import { Badge, type BadgeTone } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { FieldError, Input, Label, Select } from '../../components/ui/Input'
import { Modal } from '../../components/ui/Modal'
import { Spinner } from '../../components/ui/Spinner'

interface KvRow {
  key: string
  value: string
}

function kvRowsToRecord(rows: KvRow[]): Record<string, string> | undefined {
  const obj: Record<string, string> = {}
  for (const row of rows) {
    const k = row.key.trim()
    if (k && row.value !== '') {
      obj[k] = row.value
    }
  }
  return Object.keys(obj).length > 0 ? obj : undefined
}

function healthTone(status: string | null | undefined): BadgeTone {
  switch ((status ?? '').toLowerCase()) {
    case 'healthy':
    case 'ok':
      return 'emerald'
    case 'degraded':
      return 'amber'
    case 'error':
    case 'unhealthy':
      return 'rose'
    default:
      return 'slate'
  }
}

function KeyValueEditor({
  label,
  hint,
  rows,
  onChange,
  keyPlaceholder,
  valuePlaceholder,
  secret = true,
}: {
  label: string
  hint?: string
  rows: KvRow[]
  onChange: (rows: KvRow[]) => void
  keyPlaceholder: string
  valuePlaceholder: string
  secret?: boolean
}) {
  const addRow = () => onChange([...rows, { key: '', value: '' }])
  const removeRow = (idx: number) => onChange(rows.filter((_, i) => i !== idx))
  const updateRow = (idx: number, field: 'key' | 'value', val: string) => {
    const next = [...rows]
    next[idx] = { ...next[idx], [field]: val }
    onChange(next)
  }

  return (
    <div className="space-y-2 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <div className="flex items-center justify-between gap-2">
        <div>
          <div className="text-xs font-medium text-slate-700 dark:text-slate-200">{label}</div>
          {hint && <p className="text-[10px] text-slate-500 dark:text-slate-400">{hint}</p>}
        </div>
        <Button type="button" size="sm" variant="secondary" onClick={addRow}>
          <Plus className="h-3 w-3" />
          Add
        </Button>
      </div>
      {rows.length === 0 ? (
        <p className="text-[11px] italic text-slate-500 dark:text-slate-400">
          No entries configured.
        </p>
      ) : (
        <div className="space-y-1.5">
          {rows.map((row, idx) => (
            <div key={idx} className="flex items-center gap-2">
              <Input
                value={row.key}
                onChange={(e) => updateRow(idx, 'key', e.target.value)}
                placeholder={keyPlaceholder}
                aria-label={`${label} key ${idx + 1}`}
                className="py-1.5 font-mono text-xs"
              />
              <Input
                type={secret ? 'password' : 'text'}
                value={row.value}
                onChange={(e) => updateRow(idx, 'value', e.target.value)}
                placeholder={valuePlaceholder}
                aria-label={`${label} value ${idx + 1}`}
                className="py-1.5 font-mono text-xs"
              />
              <button
                type="button"
                onClick={() => removeRow(idx)}
                aria-label={`Remove ${label} row ${idx + 1}`}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-100 hover:text-rose-600 dark:hover:bg-rose-950 dark:hover:text-rose-400"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function CachedToolsList({ serverId }: { serverId: string }) {
  const [expandedSchemas, setExpandedSchemas] = useState<Record<string, boolean>>({})
  const { data: tools = [], isLoading, error } = useQuery({
    queryKey: ['mcp-tools', serverId],
    queryFn: () => mcpApi.listTools(serverId),
  })

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 py-2 text-xs text-slate-500">
        <Spinner className="h-4 w-4" label="Loading cached tools…" />
        Loading cached tools…
      </div>
    )
  }

  if (error) {
    return (
      <p role="alert" className="py-2 text-xs text-rose-600 dark:text-rose-400">
        {error instanceof Error ? error.message : 'Failed to load tools.'}
      </p>
    )
  }

  if (tools.length === 0) {
    return (
      <p className="py-2 text-xs text-slate-500 dark:text-slate-400">
        No cached tools. Click Refresh Tools to discover tools from this server.
      </p>
    )
  }

  return (
    <div className="space-y-2">
      {tools.map((tool) => {
        const schemaOpen = Boolean(expandedSchemas[tool.namespaced_name])
        return (
          <div
            key={tool.namespaced_name}
            className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-semibold text-slate-900 dark:text-slate-100">
                    {tool.name}
                  </span>
                  <Badge tone="slate" className="font-mono text-[10px]">
                    {tool.namespaced_name}
                  </Badge>
                </div>
                {tool.description && (
                  <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
                    {tool.description}
                  </p>
                )}
              </div>
              {tool.input_schema && (
                <button
                  type="button"
                  onClick={() =>
                    setExpandedSchemas((prev) => ({
                      ...prev,
                      [tool.namespaced_name]: !prev[tool.namespaced_name],
                    }))
                  }
                  className="text-[11px] font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                >
                  {schemaOpen ? 'Hide schema' : 'Show schema'}
                </button>
              )}
            </div>
            {schemaOpen && tool.input_schema && (
              <pre className="mt-2 max-h-48 overflow-auto rounded-lg bg-slate-50 p-2 font-mono text-[10px] text-slate-800 dark:bg-slate-950 dark:text-slate-200">
                {safeJsonStringify(tool.input_schema)}
              </pre>
            )}
          </div>
        )
      })}
    </div>
  )
}

interface McpFormState {
  name: string
  scope: McpScope
  transport: McpTransport
  url: string
  command: string
  argsText: string
  headers: KvRow[]
  env: KvRow[]
}

const emptyForm: McpFormState = {
  name: '',
  scope: 'personal',
  transport: 'streamable-http',
  url: '',
  command: '',
  argsText: '',
  headers: [],
  env: [],
}

export function McpPage() {
  const user = useAuthStore((s) => s.user)
  const isAdmin = user?.role === 'admin'
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const [formOpen, setFormOpen] = useState(false)
  const [editingServer, setEditingServer] = useState<McpServer | null>(null)
  const [form, setForm] = useState<McpFormState>(emptyForm)
  const [formError, setFormError] = useState<string | null>(null)

  const [expandedTools, setExpandedTools] = useState<Record<string, boolean>>({})
  const [refreshingId, setRefreshingId] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<McpServer | null>(null)

  const { data: servers = [], isLoading, error } = useQuery({
    queryKey: ['mcp-servers'],
    queryFn: mcpApi.listServers,
  })

  const openCreate = () => {
    setEditingServer(null)
    setForm(emptyForm)
    setFormError(null)
    setFormOpen(true)
  }

  const openEdit = (server: McpServer) => {
    setEditingServer(server)
    setForm({
      name: server.name,
      scope: server.scope,
      transport: server.transport,
      url: server.url ?? '',
      command: server.command ?? '',
      argsText: (server.args ?? []).join(' '),
      headers: [],
      env: [],
    })
    setFormError(null)
    setFormOpen(true)
  }

  const saveMutation = useMutation({
    mutationFn: (payload: McpServerCreateInput | McpServerUpdateInput) =>
      editingServer
        ? mcpApi.updateServer(editingServer.id, payload)
        : mcpApi.createServer(payload as McpServerCreateInput),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['mcp-servers'] })
      setFormOpen(false)
      pushToast(editingServer ? 'MCP server updated.' : 'MCP server registered.', 'success')
    },
    onError: (err: unknown) => {
      setFormError(err instanceof Error ? err.message : 'Failed to save MCP server.')
    },
  })

  const refreshMutation = useMutation({
    mutationFn: async (serverId: string) => {
      setRefreshingId(serverId)
      return mcpApi.refreshServer(serverId)
    },
    onSuccess: (_res, serverId) => {
      void queryClient.invalidateQueries({ queryKey: ['mcp-servers'] })
      void queryClient.invalidateQueries({ queryKey: ['mcp-tools', serverId] })
      setExpandedTools((prev) => ({ ...prev, [serverId]: true }))
      pushToast('MCP tools refreshed.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to refresh MCP tools.', 'error')
    },
    onSettled: () => setRefreshingId(null),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => mcpApi.deleteServer(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['mcp-servers'] })
      setDeleteTarget(null)
      pushToast('MCP server deleted.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to delete MCP server.', 'error')
    },
  })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    if (!form.name.trim()) {
      setFormError('Server name is required.')
      return
    }
    if (form.transport === 'stdio') {
      if (!form.command.trim()) {
        setFormError('Command is required for stdio transport.')
        return
      }
      const env = kvRowsToRecord(form.env)
      const payload: McpServerCreateInput | McpServerUpdateInput = {
        name: form.name.trim(),
        transport: form.transport,
        ...(isAdmin ? { scope: form.scope } : {}),
        command: form.command.trim(),
        args: form.argsText
          .split(/\s+/)
          .map((s) => s.trim())
          .filter(Boolean),
        url: null,
        ...(env ? { env } : {}),
      }
      saveMutation.mutate(payload)
      return
    }

    if (!form.url.trim()) {
      setFormError('Server URL is required for HTTP/SSE transports.')
      return
    }
    const headers = kvRowsToRecord(form.headers)
    const payload: McpServerCreateInput | McpServerUpdateInput = {
      name: form.name.trim(),
      transport: form.transport,
      ...(isAdmin ? { scope: form.scope } : {}),
      url: form.url.trim(),
      command: null,
      args: [],
      ...(headers ? { headers } : {}),
    }
    saveMutation.mutate(payload)
  }

  return (
    <AppShell
      title="MCP Servers"
      headerActions={
        <Button size="sm" variant="primary" onClick={openCreate}>
          <Plus className="h-3.5 w-3.5" />
          Add Server
        </Button>
      }
    >
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-5xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
                MCP Servers
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Connect Model Context Protocol tool servers and inspect their discovered tools.
              </p>
            </div>
            <Badge tone="slate">
              {servers.length} {servers.length === 1 ? 'server' : 'servers'}
            </Badge>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
            >
              {error instanceof Error ? error.message : 'Failed to load MCP servers.'}
            </div>
          )}

          {isLoading ? (
            <div className="flex justify-center py-12">
              <Spinner label="Loading MCP servers…" className="h-6 w-6" />
            </div>
          ) : servers.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center dark:border-slate-700">
              <Plug className="mx-auto h-8 w-8 text-slate-400" />
              <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">
                No MCP servers registered
              </p>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Add a streamable HTTP or SSE server to extend your bots with external tools.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {servers.map((server) => {
                const toolsOpen = Boolean(expandedTools[server.id])
                const canModify = isAdmin || server.scope === 'personal'
                return (
                  <article
                    key={server.id}
                    data-testid={`mcp-server-card-${server.id}`}
                    className="overflow-hidden rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
                  >
                    <div className="space-y-3 p-4">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                              {server.name}
                            </h2>
                            <Badge tone={healthTone(server.health_status)}>
                              {server.health_status || 'unknown'}
                            </Badge>
                            <Badge tone={server.scope === 'server' ? 'indigo' : 'slate'}>
                              {server.scope === 'server' ? (
                                <>
                                  <Globe className="h-3 w-3" />
                                  Shared
                                </>
                              ) : (
                                <>
                                  <UserIcon className="h-3 w-3" />
                                  Personal
                                </>
                              )}
                            </Badge>
                            <Badge tone="sky">
                              {server.transport === 'stdio' && <Terminal className="h-3 w-3" />}
                              {server.transport}
                            </Badge>
                            {server.has_headers && (
                              <Badge tone="emerald">
                                <KeyRound className="h-3 w-3" />
                                Headers set
                              </Badge>
                            )}
                            {server.has_env && (
                              <Badge tone="emerald">
                                <KeyRound className="h-3 w-3" />
                                Env set
                              </Badge>
                            )}
                          </div>
                          <div className="truncate font-mono text-[11px] text-slate-500 dark:text-slate-400">
                            {server.transport === 'stdio'
                              ? `${server.command ?? ''} ${(server.args ?? []).join(' ')}`.trim()
                              : server.url || '—'}
                          </div>
                        </div>

                        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={refreshingId === server.id}
                            onClick={() => refreshMutation.mutate(server.id)}
                          >
                            {refreshingId === server.id ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <RefreshCw className="h-3 w-3" />
                            )}
                            Refresh Tools
                          </Button>
                          {canModify && (
                            <>
                              <button
                                type="button"
                                onClick={() => openEdit(server)}
                                aria-label={`Edit ${server.name}`}
                                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
                              >
                                <Pencil className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() => setDeleteTarget(server)}
                                aria-label={`Delete ${server.name}`}
                                className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-100 hover:text-rose-600 dark:text-slate-400 dark:hover:bg-rose-950 dark:hover:text-rose-400"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </>
                          )}
                        </div>
                      </div>

                      {server.last_error && (
                        <div
                          role="alert"
                          className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
                        >
                          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                          <span className="break-words">{server.last_error}</span>
                        </div>
                      )}

                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500 dark:text-slate-400">
                        <span>
                          Tools:{' '}
                          <strong className="font-medium text-slate-700 dark:text-slate-200">
                            {server.tool_count ?? 0}
                          </strong>
                        </span>
                        <span>Last refreshed: {formatDateTime(server.last_refreshed_at)}</span>
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedTools((prev) => ({
                              ...prev,
                              [server.id]: !prev[server.id],
                            }))
                          }
                          aria-expanded={toolsOpen}
                          className="inline-flex items-center gap-1 font-medium text-indigo-600 hover:text-indigo-700 dark:text-indigo-400"
                        >
                          {toolsOpen ? (
                            <ChevronDown className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" />
                          )}
                          <Wrench className="h-3 w-3" />
                          {toolsOpen ? 'Hide Tools' : `Show Tools (${server.tool_count ?? 0})`}
                        </button>
                      </div>
                    </div>

                    {toolsOpen && (
                      <div className="border-t border-slate-200 bg-slate-50/70 px-4 py-3 dark:border-slate-800 dark:bg-slate-950/50">
                        <CachedToolsList serverId={server.id} />
                      </div>
                    )}
                  </article>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Register / Edit MCP Server Modal */}
      <Modal
        open={formOpen}
        title={editingServer ? 'Edit MCP Server' : 'Add MCP Server'}
        description="Secrets (headers and environment variables) are encrypted at rest and never displayed again."
        onClose={() => setFormOpen(false)}
        maxWidthClass="max-w-xl"
      >
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="mcp-name">Server Name</Label>
              <Input
                id="mcp-name"
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                placeholder="GitHub Tools"
                className="mt-1"
              />
            </div>
            <div>
              <Label htmlFor="mcp-transport">Transport</Label>
              <Select
                id="mcp-transport"
                value={form.transport}
                onChange={(e) =>
                  setForm((f) => ({ ...f, transport: e.target.value as McpTransport }))
                }
                className="mt-1"
              >
                <option value="streamable-http">streamable-http</option>
                <option value="sse">sse</option>
                {isAdmin && <option value="stdio">stdio (Admin only)</option>}
              </Select>
            </div>
          </div>

          {isAdmin && (
            <div>
              <Label htmlFor="mcp-scope">Scope</Label>
              <Select
                id="mcp-scope"
                value={form.scope}
                onChange={(e) => setForm((f) => ({ ...f, scope: e.target.value as McpScope }))}
                className="mt-1"
              >
                <option value="personal">Personal (only you)</option>
                <option value="server">Shared (all users)</option>
              </Select>
            </div>
          )}

          {form.transport === 'stdio' ? (
            <>
              <div>
                <Label htmlFor="mcp-command">Command</Label>
                <Input
                  id="mcp-command"
                  value={form.command}
                  onChange={(e) => setForm((f) => ({ ...f, command: e.target.value }))}
                  placeholder="npx"
                  className="mt-1 font-mono text-xs"
                />
              </div>
              <div>
                <Label htmlFor="mcp-args">Arguments (space-separated)</Label>
                <Input
                  id="mcp-args"
                  value={form.argsText}
                  onChange={(e) => setForm((f) => ({ ...f, argsText: e.target.value }))}
                  placeholder="-y @modelcontextprotocol/server-filesystem /workspace"
                  className="mt-1 font-mono text-xs"
                />
              </div>
              <KeyValueEditor
                label="Environment Variables"
                hint={
                  editingServer?.has_env
                    ? 'Leave empty to keep existing encrypted environment variables.'
                    : 'Write-only encrypted key-value pairs passed to the stdio process.'
                }
                rows={form.env}
                onChange={(env) => setForm((f) => ({ ...f, env }))}
                keyPlaceholder="API_KEY"
                valuePlaceholder="secret-value"
              />
            </>
          ) : (
            <>
              <div>
                <Label htmlFor="mcp-url">Server URL</Label>
                <Input
                  id="mcp-url"
                  type="url"
                  value={form.url}
                  onChange={(e) => setForm((f) => ({ ...f, url: e.target.value }))}
                  placeholder="https://mcp.example.com/mcp"
                  className="mt-1 font-mono text-xs"
                />
              </div>
              <KeyValueEditor
                label="HTTP Headers"
                hint={
                  editingServer?.has_headers
                    ? 'Leave empty to keep existing encrypted headers.'
                    : 'Write-only encrypted headers (e.g. Authorization).'
                }
                rows={form.headers}
                onChange={(headers) => setForm((f) => ({ ...f, headers }))}
                keyPlaceholder="Authorization"
                valuePlaceholder="Bearer …"
              />
            </>
          )}

          <FieldError message={formError} />

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setFormOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={saveMutation.isPending}>
              {saveMutation.isPending
                ? 'Saving…'
                : editingServer
                  ? 'Save Changes'
                  : 'Register Server'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Delete Confirmation Modal */}
      <Modal
        open={Boolean(deleteTarget)}
        title="Delete MCP server?"
        description="Bots using this server will no longer have access to its tools."
        onClose={() => setDeleteTarget(null)}
        maxWidthClass="max-w-sm"
      >
        <p className="mb-4 text-xs text-slate-700 dark:text-slate-300">
          Are you sure you want to delete <strong>{deleteTarget?.name}</strong>?
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setDeleteTarget(null)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            disabled={deleteMutation.isPending}
            onClick={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
          >
            {deleteMutation.isPending ? 'Deleting…' : 'Delete'}
          </Button>
        </div>
      </Modal>
    </AppShell>
  )
}
