import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileText, X } from 'lucide-react'
import { conversationsApi, filesApi, providersApi } from '../../api/endpoints'
import type { Bot, Conversation } from '../../types/api'
import { useUiStore } from '../../stores/uiStore'
import { Button } from '../ui/Button'
import { Label, Select } from '../ui/Input'
import { Badge } from '../ui/Badge'
import { FileAttachmentCard } from '../chat/FileAttachment'
import { BotAvatar } from '../common/BotAvatar'

export function Inspector({
  conversation,
  bot,
  onClose,
}: {
  conversation?: Conversation | null
  bot?: Bot | null
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const { data: providers = [] } = useQuery({
    queryKey: ['providers'],
    queryFn: providersApi.list,
  })

  const [draft, setDraft] = useState<{
    convoKey: string
    providerId: string
    modelId: string
  } | null>(null)

  const convoKey = `${conversation?.id ?? ''}|${conversation?.provider_id_override ?? ''}|${conversation?.model_id_override ?? ''}`
  const providerOverride =
    draft && draft.convoKey === convoKey
      ? draft.providerId
      : (conversation?.provider_id_override ?? '')
  const modelOverride =
    draft && draft.convoKey === convoKey
      ? draft.modelId
      : (conversation?.model_id_override ?? '')

  const { data: models = [] } = useQuery({
    queryKey: ['provider-models', providerOverride],
    queryFn: () => providersApi.listModels(providerOverride),
    enabled: Boolean(providerOverride),
  })

  const { data: files = [] } = useQuery({
    queryKey: ['files', conversation?.id],
    queryFn: () => filesApi.list(conversation?.id),
    enabled: Boolean(conversation?.id),
  })

  const updateOverrideMutation = useMutation({
    mutationFn: () => {
      if (!conversation) throw new Error('No conversation selected')
      return conversationsApi.update(conversation.id, {
        provider_id_override: providerOverride || null,
        model_id_override: modelOverride.trim() || null,
      })
    },
    onSuccess: () => {
      setDraft(null)
      void queryClient.invalidateQueries({ queryKey: ['conversation', conversation?.id] })
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
      pushToast('Model override updated.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to update override.', 'error')
    },
  })

  const clearOverride = () => {
    if (!conversation) return
    setDraft(null)
    conversationsApi
      .update(conversation.id, {
        provider_id_override: null,
        model_id_override: null,
      })
      .then(() => {
        void queryClient.invalidateQueries({ queryKey: ['conversation', conversation.id] })
        void queryClient.invalidateQueries({ queryKey: ['conversations'] })
        pushToast('Model override cleared (using bot default).', 'info')
      })
      .catch((err: unknown) => {
        pushToast(err instanceof Error ? err.message : 'Failed to clear override.', 'error')
      })
  }

  return (
    <aside
      aria-label="Conversation inspector"
      className="flex h-full w-full flex-col border-l border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900/95"
    >
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300">
          Inspector
        </h2>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close inspector"
          className="rounded-lg p-1 text-slate-500 hover:bg-slate-200 dark:text-slate-400 dark:hover:bg-slate-800"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto p-4">
        {bot && (
          <section className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Bot
            </h3>
            <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-950">
              <div className="flex items-center gap-2">
                <BotAvatar
                  icon={bot.avatar_icon}
                  name={bot.name}
                  className="h-7 w-7 rounded-lg bg-indigo-50 text-base dark:bg-indigo-950"
                  iconClassName="h-4 w-4 text-indigo-600 dark:text-indigo-300"
                />
                <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                  {bot.name}
                </span>
                {bot.is_default && <Badge tone="indigo">Default</Badge>}
              </div>
              {bot.description && (
                <p className="mt-1.5 text-xs text-slate-600 dark:text-slate-400">
                  {bot.description}
                </p>
              )}
              <div className="mt-2.5 flex flex-wrap gap-1.5 text-[10px]">
                <Badge tone="slate">temp: {bot.temperature}</Badge>
                {bot.model_id && <Badge tone="sky">{bot.model_id}</Badge>}
              </div>
              {bot.system_prompt && (
                <div className="mt-3">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                    System prompt
                  </div>
                  <p className="mt-1 max-h-28 overflow-y-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-2 text-[11px] text-slate-700 dark:bg-slate-900 dark:text-slate-300">
                    {bot.system_prompt}
                  </p>
                </div>
              )}
            </div>
          </section>
        )}

        {conversation && (
          <section className="space-y-2.5">
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Model Override (this chat)
            </h3>
            <div className="space-y-2.5 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-950">
              <div>
                <Label htmlFor="inspector-provider">Provider</Label>
                <Select
                  id="inspector-provider"
                  value={providerOverride}
                  onChange={(e) =>
                    setDraft({ convoKey, providerId: e.target.value, modelId: '' })
                  }
                  className="mt-1"
                >
                  <option value="">Use bot default</option>
                  {providers.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.type})
                    </option>
                  ))}
                </Select>
              </div>
              <div>
                <Label htmlFor="inspector-model">Model ID</Label>
                {models.length > 0 ? (
                  <Select
                    id="inspector-model"
                    value={modelOverride}
                    onChange={(e) =>
                      setDraft({ convoKey, providerId: providerOverride, modelId: e.target.value })
                    }
                    className="mt-1"
                  >
                    <option value="">Use bot default</option>
                    {models.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name || m.id}
                      </option>
                    ))}
                  </Select>
                ) : (
                  <input
                    id="inspector-model"
                    type="text"
                    value={modelOverride}
                    onChange={(e) =>
                      setDraft({ convoKey, providerId: providerOverride, modelId: e.target.value })
                    }
                    placeholder="e.g. gpt-4o, llama3.2"
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                  />
                )}
              </div>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => updateOverrideMutation.mutate()}
                  disabled={updateOverrideMutation.isPending}
                  className="flex-1"
                >
                  Apply
                </Button>
                <Button size="sm" variant="secondary" onClick={clearOverride}>
                  Reset
                </Button>
              </div>
            </div>
          </section>
        )}

        {conversation && (
          <section className="space-y-2">
            <h3 className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              <FileText className="h-3.5 w-3.5" />
              Files ({files.length})
            </h3>
            {files.length === 0 ? (
              <p className="text-xs text-slate-400">No files in this conversation.</p>
            ) : (
              <div className="space-y-2">
                {files.map((file) => (
                  <FileAttachmentCard key={file.id} file={file} />
                ))}
              </div>
            )}
          </section>
        )}
      </div>
    </aside>
  )
}
