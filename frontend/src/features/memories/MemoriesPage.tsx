import { useEffect, useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Bot as BotIcon,
  Brain,
  Globe,
  Pencil,
  Plus,
  Search,
  Tag,
  Trash2,
  X,
} from 'lucide-react'
import { botsApi, memoriesApi } from '../../api/endpoints'
import type { Memory, MemoryCreateInput, MemoryScope } from '../../types/api'
import { useUiStore } from '../../stores/uiStore'
import { formatDateTime } from '../../lib/format'
import { AppShell } from '../../components/layout/AppShell'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { FieldError, Input, Label, Select, Textarea } from '../../components/ui/Input'
import { Modal } from '../../components/ui/Modal'
import { Spinner } from '../../components/ui/Spinner'

function parseTags(raw: string): string[] {
  return Array.from(
    new Set(
      raw
        .split(',')
        .map((t) => t.trim())
        .filter(Boolean),
    ),
  )
}

export function MemoriesPage() {
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const [scopeFilter, setScopeFilter] = useState<'all' | MemoryScope>('all')
  const [botFilter, setBotFilter] = useState<string>('')
  const [searchInput, setSearchInput] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')

  // Create modal
  const [createOpen, setCreateOpen] = useState(false)
  const [createScope, setCreateScope] = useState<MemoryScope>('global')
  const [createBotId, setCreateBotId] = useState('')
  const [createContent, setCreateContent] = useState('')
  const [createTags, setCreateTags] = useState('')
  const [createError, setCreateError] = useState<string | null>(null)

  // Inline edit
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editContent, setEditContent] = useState('')
  const [editTags, setEditTags] = useState('')

  // Delete confirmation
  const [deleteTarget, setDeleteTarget] = useState<Memory | null>(null)

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedQuery(searchInput.trim()), 200)
    return () => window.clearTimeout(t)
  }, [searchInput])

  const { data: bots = [] } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })

  const botMap = new Map(bots.map((b) => [b.id, b]))

  const queryParams = {
    scope: scopeFilter === 'all' ? undefined : scopeFilter,
    bot_id: scopeFilter === 'bot' && botFilter ? botFilter : undefined,
    q: debouncedQuery || undefined,
  }

  const { data: memories = [], isLoading, error } = useQuery({
    queryKey: ['memories', queryParams],
    queryFn: () => memoriesApi.list(queryParams),
  })

  const createMutation = useMutation({
    mutationFn: (payload: MemoryCreateInput) => memoriesApi.create(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['memories'] })
      setCreateOpen(false)
      setCreateContent('')
      setCreateTags('')
      setCreateError(null)
      pushToast('Memory added.', 'success')
    },
    onError: (err: unknown) => {
      setCreateError(err instanceof Error ? err.message : 'Failed to save memory.')
    },
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, content, tags }: { id: string; content: string; tags: string[] }) =>
      memoriesApi.update(id, { content, tags }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['memories'] })
      setEditingId(null)
      pushToast('Memory updated.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to update memory.', 'error')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => memoriesApi.delete(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['memories'] })
      setDeleteTarget(null)
      pushToast('Memory deleted.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to delete memory.', 'error')
    },
  })

  const openCreateModal = () => {
    setCreateScope(scopeFilter === 'bot' ? 'bot' : 'global')
    setCreateBotId(botFilter || bots[0]?.id || '')
    setCreateContent('')
    setCreateTags('')
    setCreateError(null)
    setCreateOpen(true)
  }

  const handleCreateSubmit = (e: FormEvent) => {
    e.preventDefault()
    setCreateError(null)
    const content = createContent.trim()
    if (!content) {
      setCreateError('Memory content is required.')
      return
    }
    if (createScope === 'bot' && !createBotId) {
      setCreateError('Select a bot for bot-scoped memory.')
      return
    }
    createMutation.mutate({
      scope: createScope,
      bot_id: createScope === 'bot' ? createBotId : null,
      content,
      tags: parseTags(createTags),
    })
  }

  const startEdit = (mem: Memory) => {
    setEditingId(mem.id)
    setEditContent(mem.content)
    setEditTags((mem.tags ?? []).join(', '))
  }

  const saveEdit = (mem: Memory) => {
    const content = editContent.trim()
    if (!content) {
      pushToast('Memory content cannot be empty.', 'error')
      return
    }
    updateMutation.mutate({
      id: mem.id,
      content,
      tags: parseTags(editTags),
    })
  }

  return (
    <AppShell
      title="Memories"
      headerActions={
        <Button size="sm" variant="primary" onClick={openCreateModal}>
          <Plus className="h-3.5 w-3.5" />
          Add Memory
        </Button>
      }
    >
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-4xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
                Persistent Memories
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Facts saved globally across all bots or scoped to a specific bot.
              </p>
            </div>
            <Badge tone="slate">
              {memories.length} {memories.length === 1 ? 'memory' : 'memories'}
            </Badge>
          </div>

          {/* Filters */}
          <div className="flex flex-col gap-2.5 rounded-2xl border border-slate-200 bg-white p-3 sm:flex-row sm:items-center dark:border-slate-800 dark:bg-slate-900">
            <div className="flex shrink-0 items-center gap-1 rounded-lg bg-slate-100 p-1 dark:bg-slate-800">
              {(['all', 'global', 'bot'] as const).map((scope) => (
                <button
                  key={scope}
                  type="button"
                  onClick={() => {
                    setScopeFilter(scope)
                    if (scope !== 'bot') setBotFilter('')
                  }}
                  aria-pressed={scopeFilter === scope}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium capitalize transition-colors ${
                    scopeFilter === scope
                      ? 'bg-white text-slate-900 shadow-xs dark:bg-slate-900 dark:text-white'
                      : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white'
                  }`}
                >
                  {scope}
                </button>
              ))}
            </div>

            {scopeFilter === 'bot' && (
              <div className="sm:w-48">
                <Select
                  aria-label="Filter by bot"
                  value={botFilter}
                  onChange={(e) => setBotFilter(e.target.value)}
                  className="py-1.5 text-xs"
                >
                  <option value="">All bots</option>
                  {bots.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </Select>
              </div>
            )}

            <div className="relative flex-1">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <Input
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search memories…"
                aria-label="Search memories"
                className="py-1.5 pl-8 pr-7 text-xs"
              />
              {searchInput && (
                <button
                  type="button"
                  onClick={() => {
                    setSearchInput('')
                    setDebouncedQuery('')
                  }}
                  aria-label="Clear search"
                  className="absolute top-1/2 right-2 -translate-y-1/2 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
            >
              {error instanceof Error ? error.message : 'Failed to load memories.'}
            </div>
          )}

          {isLoading ? (
            <div className="flex justify-center py-12">
              <Spinner label="Loading memories…" className="h-6 w-6" />
            </div>
          ) : memories.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center dark:border-slate-700">
              <Brain className="mx-auto h-8 w-8 text-slate-400" />
              <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">
                No memories found
              </p>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                {debouncedQuery
                  ? 'Try clearing your search or changing the scope filter.'
                  : 'Add a memory manually or enable the memory tool on a bot.'}
              </p>
            </div>
          ) : (
            <div className="space-y-2.5">
              {memories.map((mem) => {
                const isEditing = editingId === mem.id
                const bot = mem.bot_id ? botMap.get(mem.bot_id) : undefined
                return (
                  <article
                    key={mem.id}
                    data-testid={`memory-card-${mem.id}`}
                    className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
                  >
                    {isEditing ? (
                      <div className="space-y-3">
                        <div>
                          <Label htmlFor={`edit-content-${mem.id}`}>Content</Label>
                          <Textarea
                            id={`edit-content-${mem.id}`}
                            rows={3}
                            value={editContent}
                            onChange={(e) => setEditContent(e.target.value)}
                            className="mt-1 text-xs"
                          />
                        </div>
                        <div>
                          <Label htmlFor={`edit-tags-${mem.id}`}>Tags (comma-separated)</Label>
                          <Input
                            id={`edit-tags-${mem.id}`}
                            value={editTags}
                            onChange={(e) => setEditTags(e.target.value)}
                            placeholder="preferences, project, research"
                            className="mt-1 text-xs"
                          />
                        </div>
                        <div className="flex justify-end gap-2">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => setEditingId(null)}
                          >
                            Cancel
                          </Button>
                          <Button
                            size="sm"
                            variant="primary"
                            disabled={updateMutation.isPending}
                            onClick={() => saveEdit(mem)}
                          >
                            {updateMutation.isPending ? 'Saving…' : 'Save'}
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0 flex-1 space-y-2">
                          <p className="whitespace-pre-wrap break-words text-sm text-slate-900 dark:text-slate-100">
                            {mem.content}
                          </p>
                          <div className="flex flex-wrap items-center gap-1.5">
                            {mem.scope === 'global' ? (
                              <Badge tone="indigo">
                                <Globe className="h-3 w-3" />
                                Global
                              </Badge>
                            ) : (
                              <Badge tone="sky">
                                <BotIcon className="h-3 w-3" />
                                {bot?.name ?? 'Bot memory'}
                              </Badge>
                            )}
                            <Badge tone={mem.source === 'tool' ? 'emerald' : 'slate'}>
                              {mem.source === 'tool' ? 'Tool' : 'User'}
                            </Badge>
                            {mem.tags?.map((tag) => (
                              <Badge key={tag} tone="amber">
                                <Tag className="h-2.5 w-2.5" />
                                {tag}
                              </Badge>
                            ))}
                            <span className="ml-1 text-[10px] text-slate-500 dark:text-slate-400">
                              Updated {formatDateTime(mem.updated_at)}
                            </span>
                          </div>
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            onClick={() => startEdit(mem)}
                            aria-label={`Edit memory ${mem.id}`}
                            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(mem)}
                            aria-label={`Delete memory ${mem.id}`}
                            className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-100 hover:text-rose-600 dark:text-slate-400 dark:hover:bg-rose-950 dark:hover:text-rose-400"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    )}
                  </article>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Create Memory Modal */}
      <Modal
        open={createOpen}
        title="Add Memory"
        description="Store a persistent fact that bots can recall in future conversations."
        onClose={() => setCreateOpen(false)}
      >
        <form onSubmit={handleCreateSubmit} className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="memory-scope">Scope</Label>
              <Select
                id="memory-scope"
                value={createScope}
                onChange={(e) => setCreateScope(e.target.value as MemoryScope)}
                className="mt-1"
              >
                <option value="global">Global (all bots)</option>
                <option value="bot">Bot-specific</option>
              </Select>
            </div>
            {createScope === 'bot' && (
              <div>
                <Label htmlFor="memory-bot">Bot</Label>
                <Select
                  id="memory-bot"
                  value={createBotId}
                  onChange={(e) => setCreateBotId(e.target.value)}
                  className="mt-1"
                >
                  <option value="">Select a bot…</option>
                  {bots.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </Select>
              </div>
            )}
          </div>

          <div>
            <Label htmlFor="memory-content">Content</Label>
            <Textarea
              id="memory-content"
              rows={4}
              value={createContent}
              onChange={(e) => setCreateContent(e.target.value)}
              placeholder="e.g. Prefer concise TypeScript examples with strict typing."
              className="mt-1"
            />
          </div>

          <div>
            <Label htmlFor="memory-tags">Tags (comma-separated)</Label>
            <Input
              id="memory-tags"
              value={createTags}
              onChange={(e) => setCreateTags(e.target.value)}
              placeholder="preferences, coding"
              className="mt-1"
            />
          </div>

          <FieldError message={createError} />

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={createMutation.isPending}>
              {createMutation.isPending ? 'Saving…' : 'Save Memory'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Delete Confirmation Modal */}
      <Modal
        open={Boolean(deleteTarget)}
        title="Delete memory?"
        description="This memory will be permanently removed and will no longer be injected into bot context."
        onClose={() => setDeleteTarget(null)}
        maxWidthClass="max-w-sm"
      >
        <p className="mb-4 line-clamp-3 rounded-lg bg-slate-50 p-2.5 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
          {deleteTarget?.content}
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
