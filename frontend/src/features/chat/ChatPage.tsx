import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MessageSquarePlus, Sparkles } from 'lucide-react'
import {
  adminApi,
  approvalsApi,
  botsApi,
  conversationsApi,
  delegationsApi,
  providersApi,
} from '../../api/endpoints'
import type { DelegationRecord, FileRecord, Message, SseEvent, ToolCallItem } from '../../types/api'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import { isModelVisionCapable } from '../../lib/models'
import { DEFAULT_MAX_UPLOAD_BYTES } from '../../lib/format'
import { AppShell } from '../../components/layout/AppShell'
import { Inspector } from '../../components/layout/Inspector'
import { MessageBubble } from '../../components/chat/MessageBubble'
import { Composer } from '../../components/chat/Composer'
import { Badge } from '../../components/ui/Badge'
import { Spinner } from '../../components/ui/Spinner'
import { BotAvatar } from '../../components/common/BotAvatar'

function upsertToolCall(list: ToolCallItem[], next: Partial<ToolCallItem> & { id: string; name: string; status: ToolCallItem['status'] }): ToolCallItem[] {
  const idx = list.findIndex((t) => t.id === next.id)
  if (idx === -1) {
    return [...list, { arguments: null, ...next }]
  }
  const copy = [...list]
  const existing = copy[idx]
  copy[idx] = {
    ...existing,
    ...next,
    arguments: next.arguments !== undefined ? next.arguments : existing.arguments,
  }
  return copy
}

function mergeMessages(existing: Message[], incoming: Message[]): Message[] {
  const map = new Map<string, Message>()
  for (const m of existing) map.set(m.id, m)
  for (const m of incoming) {
    const prev = map.get(m.id)
    map.set(m.id, prev ? { ...prev, ...m } : m)
  }
  return Array.from(map.values()).sort((a, b) => {
    if (a.seq !== b.seq) return a.seq - b.seq
    return a.created_at.localeCompare(b.created_at)
  })
}

export function ChatPage() {
  const { conversationId } = useParams<{ conversationId?: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const { data: bots = [] } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })

  const startChatWithBot = useMutation({
    mutationFn: (botId: string) => conversationsApi.create({ bot_id: botId }),
    onSuccess: (convo) => {
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
      navigate(`/c/${convo.id}`)
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to start chat.', 'error')
    },
  })

  if (!conversationId) {
    return (
      <AppShell title="AnyBot">
        <div className="flex flex-1 flex-col items-center justify-center overflow-y-auto p-6 text-center">
          <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-indigo-100 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-400">
            <Sparkles className="h-7 w-7" />
          </div>
          <h2 className="text-xl font-semibold text-slate-900 dark:text-slate-100">
            Welcome to AnyBot
          </h2>
          <p className="mt-1.5 max-w-md text-sm text-slate-500 dark:text-slate-400">
            Pick a bot below to start a new streaming conversation, or choose an existing chat from
            the sidebar.
          </p>

          {bots.length > 0 ? (
            <div className="mt-6 grid w-full max-w-2xl grid-cols-1 gap-3 sm:grid-cols-2">
              {bots.map((b) => (
                <button
                  key={b.id}
                  type="button"
                  onClick={() => startChatWithBot.mutate(b.id)}
                  disabled={startChatWithBot.isPending}
                  className="flex items-start gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-xs transition-all hover:border-indigo-400 hover:shadow-md dark:border-slate-800 dark:bg-slate-900 dark:hover:border-indigo-500"
                >
                  <BotAvatar
                    icon={b.avatar_icon}
                    name={b.name}
                    className="h-10 w-10 rounded-xl bg-indigo-50 text-lg dark:bg-indigo-950"
                    iconClassName="h-5 w-5 text-indigo-500"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-sm font-semibold text-slate-900 dark:text-slate-100">
                        {b.name}
                      </span>
                      {b.is_default && <Badge tone="indigo">Default</Badge>}
                    </div>
                    <p className="mt-0.5 line-clamp-2 text-xs text-slate-500 dark:text-slate-400">
                      {b.description || 'Custom assistant'}
                    </p>
                    {b.model_id && (
                      <p className="mt-1.5 font-mono text-[10px] text-slate-400">{b.model_id}</p>
                    )}
                  </div>
                </button>
              ))}
            </div>
          ) : (
            <button
              type="button"
              onClick={() => navigate('/bots')}
              className="mt-6 inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700"
            >
              <MessageSquarePlus className="h-4 w-4" />
              Create your first bot
            </button>
          )}
        </div>
      </AppShell>
    )
  }

  return <ActiveConversation key={conversationId} conversationId={conversationId} />
}

function ActiveConversation({ conversationId }: { conversationId: string }) {
  const queryClient = useQueryClient()
  const user = useAuthStore((s) => s.user)
  const isOnline = useUiStore((s) => s.isOnline)
  const setIsReconnecting = useUiStore((s) => s.setIsReconnecting)
  const setStreamError = useUiStore((s) => s.setStreamError)

  const [localMessages, setLocalMessages] = useState<Message[]>([])
  const [liveDelegations, setLiveDelegations] = useState<Record<string, DelegationRecord>>({})
  const [streamingMsgId, setStreamingMsgId] = useState<string | null>(null)
  const [isStreaming, setIsStreaming] = useState(false)
  const [isStopping, setIsStopping] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const scrollEndRef = useRef<HTMLDivElement>(null)
  const lastSeqRef = useRef<number>(0)
  const prevOnlineRef = useRef<boolean>(isOnline)
  const mountedRef = useRef<boolean>(true)

  const { data: bots = [] } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })

  const { data: providers = [] } = useQuery({
    queryKey: ['providers'],
    queryFn: providersApi.list,
  })

  const { data: adminSettings } = useQuery({
    queryKey: ['admin-settings'],
    queryFn: adminApi.getSettings,
    enabled: user?.role === 'admin',
    staleTime: 60_000,
  })

  const { data: conversation, isLoading: loadingConvo } = useQuery({
    queryKey: ['conversation', conversationId],
    queryFn: () => conversationsApi.get(conversationId),
  })

  const { data: initialMessages = [], isLoading: loadingMessages } = useQuery({
    queryKey: ['messages', conversationId],
    queryFn: () => conversationsApi.listMessages(conversationId),
  })

  // Derive displayed messages cleanly by merging server history with live local updates.
  const rawMessages = useMemo(
    () => mergeMessages(initialMessages, localMessages),
    [initialMessages, localMessages],
  )

  const needsApprovalLookup = useMemo(
    () =>
      rawMessages.some((m) =>
        m.tool_calls?.some(
          (tc) =>
            (tc.status === 'awaiting_approval' || tc.status === 'pending') &&
            !tc.approval_id,
        ),
      ),
    [rawMessages],
  )

  const { data: pendingApprovals = [] } = useQuery({
    queryKey: ['approvals', 'pending'],
    queryFn: () => approvalsApi.list('pending'),
    enabled: needsApprovalLookup,
    retry: false,
  })

  const hasDelegations = useMemo(
    () =>
      rawMessages.some((m) =>
        m.tool_calls?.some(
          (tc) => tc.name === 'delegate_to_bot' || tc.name === 'message_bot',
        ),
      ),
    [rawMessages],
  )

  const { data: serverDelegations = [] } = useQuery({
    queryKey: ['delegations', conversationId],
    queryFn: () => delegationsApi.listByConversation(conversationId),
    enabled: hasDelegations,
    retry: false,
  })

  const delegationsById = useMemo(() => {
    const map = new Map<string, DelegationRecord>()
    for (const d of serverDelegations) map.set(d.id, d)
    for (const d of Object.values(liveDelegations)) {
      const prev = map.get(d.id)
      map.set(d.id, prev ? { ...prev, ...d } : d)
    }
    return map
  }, [liveDelegations, serverDelegations])

  const botMap = useMemo(() => new Map(bots.map((b) => [b.id, b])), [bots])

  const messages = useMemo(() => {
    if (pendingApprovals.length === 0) return rawMessages
    const byToolCallId = new Map(pendingApprovals.map((a) => [a.tool_call_id, a]))
    return rawMessages.map((m) => {
      if (!m.tool_calls || m.tool_calls.length === 0) return m
      let changed = false
      const updated = m.tool_calls.map((tc) => {
        const approval = byToolCallId.get(tc.id)
        if (!approval || tc.approval_id) return tc
        changed = true
        return {
          ...tc,
          approval_id: approval.id,
          expires_at: approval.expires_at ?? tc.expires_at ?? null,
          arguments: tc.arguments ?? approval.arguments,
        }
      })
      return changed ? { ...m, tool_calls: updated } : m
    })
  }, [rawMessages, pendingApprovals])

  const maxSeq = useMemo(
    () => messages.reduce((acc, m) => Math.max(acc, m.seq ?? 0), 0),
    [messages],
  )

  useEffect(() => {
    lastSeqRef.current = maxSeq
  }, [maxSeq])

  const bot = useMemo(
    () => (conversation?.bot_id ? (bots.find((b) => b.id === conversation.bot_id) ?? null) : null),
    [bots, conversation],
  )

  const activeProviderId = conversation?.provider_id_override || bot?.provider_id || null
  const activeModelId = conversation?.model_id_override || bot?.model_id || null
  const activeProvider = useMemo(
    () => (activeProviderId ? (providers.find((p) => p.id === activeProviderId) ?? null) : null),
    [providers, activeProviderId],
  )

  const { data: providerModels = [] } = useQuery({
    queryKey: ['provider-models', activeProviderId],
    queryFn: () => providersApi.listModels(activeProviderId!),
    enabled: Boolean(activeProviderId),
    staleTime: 60_000,
  })

  const activeModelInfo = useMemo(
    () => providerModels.find((m) => m.id === activeModelId) ?? null,
    [providerModels, activeModelId],
  )

  const modelSupportsVision = useMemo(
    () => isModelVisionCapable(activeModelId, activeProvider, activeModelInfo),
    [activeModelId, activeProvider, activeModelInfo],
  )

  const lastMessageContent = messages[messages.length - 1]?.content ?? ''

  // Scroll to bottom when messages change or stream
  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: isStreaming ? 'auto' : 'smooth' })
  }, [messages.length, lastMessageContent, isStreaming])

  // Clean up on unmount
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      abortRef.current?.abort()
      setStreamError(null)
    }
  }, [setStreamError])

  const applySseEvent = useCallback(
    (evt: SseEvent, tempAssistantId: string, tempUserId?: string) => {
      const targetSeq = evt.id ? Number(evt.id) : NaN
      if (Number.isFinite(targetSeq) && targetSeq > lastSeqRef.current) {
        lastSeqRef.current = targetSeq
      }

      switch (evt.event) {
        case 'message_start': {
          const d = evt.data
          // The backend auto-titles a "New conversation" when the first user
          // message is persisted, so refresh the conversation + list now.
          void queryClient.invalidateQueries({ queryKey: ['conversation', conversationId] })
          void queryClient.invalidateQueries({ queryKey: ['conversations'] })
          setStreamingMsgId(d.message_id)
          if (typeof d.seq === 'number' && d.seq > lastSeqRef.current) {
            lastSeqRef.current = d.seq
          }
          setLocalMessages((prev) => {
            let next = prev.map((m) => {
              if (tempUserId && m.id === tempUserId && d.user_message_id) {
                return { ...m, id: d.user_message_id }
              }
              if (m.id === tempAssistantId) {
                return {
                  ...m,
                  id: d.message_id,
                  model_id: d.model_id ?? m.model_id,
                  provider_id: d.provider_id ?? m.provider_id,
                  status: 'streaming' as const,
                  notice: d.notice ?? m.notice,
                  seq: d.seq ?? m.seq,
                }
              }
              return m
            })
            if (!next.some((m) => m.id === d.message_id)) {
              next = [
                ...next,
                {
                  id: d.message_id,
                  conversation_id: d.conversation_id,
                  user_id: user?.id ?? '',
                  role: 'assistant',
                  content: '',
                  status: 'streaming',
                  tool_calls: [],
                  provider_id: d.provider_id ?? null,
                  model_id: d.model_id ?? null,
                  usage: null,
                  error: null,
                  seq: d.seq ?? lastSeqRef.current + 1,
                  created_at: d.created_at ?? new Date().toISOString(),
                  updated_at: d.created_at ?? new Date().toISOString(),
                  notice: d.notice ?? null,
                },
              ]
            }
            return next
          })
          break
        }
        case 'token': {
          const { message_id, delta } = evt.data
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === message_id || m.id === tempAssistantId
                ? { ...m, content: m.content + delta, status: 'streaming' }
                : m,
            ),
          )
          break
        }
        case 'tool_call_start': {
          const d = evt.data
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === d.message_id || m.id === tempAssistantId
                ? {
                    ...m,
                    tool_calls: upsertToolCall(m.tool_calls, {
                      id: d.tool_call_id,
                      name: d.name,
                      arguments: d.arguments,
                      status: 'running',
                      started_at: d.started_at ?? new Date().toISOString(),
                    }),
                  }
                : m,
            ),
          )
          break
        }
        case 'tool_approval_required': {
          const d = evt.data
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === d.message_id || m.id === tempAssistantId
                ? {
                    ...m,
                    status: 'awaiting_approval',
                    tool_calls: upsertToolCall(m.tool_calls, {
                      id: d.tool_call_id,
                      name: d.name,
                      arguments: d.arguments,
                      status: 'awaiting_approval',
                      approval_id: d.approval_id,
                      expires_at: d.expires_at ?? null,
                    }),
                  }
                : m,
            ),
          )
          break
        }
        case 'tool_call_result': {
          const d = evt.data
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === d.message_id || m.id === tempAssistantId
                ? {
                    ...m,
                    tool_calls: upsertToolCall(m.tool_calls, {
                      id: d.tool_call_id,
                      name: d.name,
                      status: d.status,
                      output: d.output,
                      error: d.error ?? null,
                      truncated: d.truncated,
                      output_file_id: d.output_file_id ?? null,
                      duration_ms: d.duration_ms ?? null,
                      finished_at: d.finished_at ?? new Date().toISOString(),
                    }),
                  }
                : m,
            ),
          )
          if (d.name === 'delegate_to_bot' || d.name === 'message_bot') {
            void queryClient.invalidateQueries({ queryKey: ['delegations', conversationId] })
          }
          break
        }
        case 'delegation_update': {
          const d = evt.data
          setLiveDelegations((prev) => {
            const existing = prev[d.delegation_id]
            return {
              ...prev,
              [d.delegation_id]: {
                id: d.delegation_id,
                parent_conversation_id: conversationId,
                parent_message_id: d.message_id ?? existing?.parent_message_id ?? null,
                caller_bot_id: d.caller_bot_id ?? existing?.caller_bot_id ?? null,
                caller_bot_name: existing?.caller_bot_name ?? null,
                target_bot_id: d.target_bot_id ?? existing?.target_bot_id ?? null,
                target_bot_name: d.target_bot_name ?? existing?.target_bot_name ?? null,
                target_conversation_id:
                  d.target_conversation_id ?? existing?.target_conversation_id ?? null,
                depth: existing?.depth ?? 1,
                mode: d.mode ?? existing?.mode ?? 'sync',
                task: existing?.task ?? '',
                context: existing?.context ?? null,
                status: d.status,
                response_text: d.response_text ?? existing?.response_text ?? null,
                error: d.error ?? existing?.error ?? null,
                duration_ms: d.duration_ms ?? existing?.duration_ms ?? null,
                created_at: existing?.created_at ?? new Date().toISOString(),
                completed_at:
                  d.status === 'completed' ||
                  d.status === 'failed' ||
                  d.status === 'timed_out' ||
                  d.status === 'cancelled'
                    ? new Date().toISOString()
                    : null,
              },
            }
          })
          break
        }
        case 'notice': {
          const d = evt.data
          setLocalMessages((prev) =>
            prev.map((m) =>
              !d.message_id || m.id === d.message_id || m.id === tempAssistantId
                ? { ...m, notice: d.message }
                : m,
            ),
          )
          break
        }
        case 'message_end': {
          const d = evt.data
          const finalStatus =
            d.finish_reason === 'stopped'
              ? 'stopped'
              : d.finish_reason === 'error'
                ? 'error'
                : 'complete'
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === d.message_id || m.id === tempAssistantId
                ? {
                    ...m,
                    status: finalStatus,
                    usage: d.usage ?? m.usage,
                    notice: d.notice ?? m.notice,
                  }
                : m,
            ),
          )
          setIsStreaming(false)
          setIsStopping(false)
          setStreamingMsgId(null)
          void queryClient.invalidateQueries({ queryKey: ['conversations'] })
          void queryClient.invalidateQueries({ queryKey: ['conversation', conversationId] })
          break
        }
        case 'workspace_changed': {
          const d = evt.data
          if (d.entity === 'bot') {
            void queryClient.invalidateQueries({ queryKey: ['bots'] })
            void queryClient.invalidateQueries({ queryKey: ['rooms'] })
          } else if (d.entity === 'room') {
            void queryClient.invalidateQueries({ queryKey: ['rooms'] })
            void queryClient.invalidateQueries({ queryKey: ['room', d.id] })
          } else if (d.entity === 'workflow') {
            void queryClient.invalidateQueries({ queryKey: ['room-workflows'] })
            void queryClient.invalidateQueries({ queryKey: ['rooms'] })
            void queryClient.invalidateQueries({ queryKey: ['room'] })
          }
          break
        }
        case 'error': {
          const d = evt.data
          setLocalMessages((prev) =>
            prev.map((m) =>
              !d.message_id || m.id === d.message_id || m.id === tempAssistantId
                ? { ...m, status: 'error', error: d.message }
                : m,
            ),
          )
          setIsStreaming(false)
          setIsStopping(false)
          setStreamingMsgId(null)
          break
        }
      }
    },
    [conversationId, queryClient, user?.id],
  )

  const syncMissedMessages = useCallback(async () => {
    setIsReconnecting(true)
    setStreamError(null)
    try {
      const missed = await conversationsApi.listMessages(conversationId, {
        after_seq: lastSeqRef.current > 0 ? lastSeqRef.current : undefined,
      })
      if (!mountedRef.current) return
      if (missed.length > 0) {
        setLocalMessages((prev) => mergeMessages(prev, missed))
      }

      const activeAssistant = missed.find(
        (m) => m.role === 'assistant' && (m.status === 'streaming' || m.status === 'pending'),
      )
      if (activeAssistant && !abortRef.current) {
        const controller = new AbortController()
        abortRef.current = controller
        setIsStreaming(true)
        setStreamingMsgId(activeAssistant.id)
        await conversationsApi.reattachStream(
          conversationId,
          activeAssistant.seq > 0 ? activeAssistant.seq - 1 : undefined,
          (evt) => applySseEvent(evt, activeAssistant.id),
          controller.signal,
        )
        setIsStreaming(false)
        setStreamingMsgId(null)
        abortRef.current = null
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      setStreamError('Connection lost while syncing messages. Tap Retry to reconnect.')
    } finally {
      setIsReconnecting(false)
    }
  }, [applySseEvent, conversationId, setIsReconnecting, setStreamError])

  useEffect(() => {
    if (!prevOnlineRef.current && isOnline) {
      void syncMissedMessages()
    }
    prevOnlineRef.current = isOnline
  }, [isOnline, syncMissedMessages])

  const handleSend = useCallback(
    async (content: string, files: FileRecord[]) => {
      if (isStreaming) return

      const nowIso = new Date().toISOString()
      const tempUserId = `temp-user-${Date.now()}`
      const tempAssistantId = `temp-assistant-${Date.now()}`
      const nextSeq = lastSeqRef.current + 1

      const userMsg: Message = {
        id: tempUserId,
        conversation_id: conversationId,
        user_id: user?.id ?? '',
        role: 'user',
        content,
        status: 'complete',
        tool_calls: [],
        provider_id: null,
        model_id: null,
        usage: null,
        error: null,
        seq: nextSeq,
        created_at: nowIso,
        updated_at: nowIso,
        files,
        file_ids: files.map((f) => f.id),
      }

      const assistantPlaceholder: Message = {
        id: tempAssistantId,
        conversation_id: conversationId,
        user_id: user?.id ?? '',
        role: 'assistant',
        content: '',
        status: 'pending',
        tool_calls: [],
        provider_id: activeProviderId,
        model_id: activeModelId,
        usage: null,
        error: null,
        seq: nextSeq + 1,
        created_at: nowIso,
        updated_at: nowIso,
      }

      setLocalMessages((prev) => [...prev, userMsg, assistantPlaceholder])
      setIsStreaming(true)
      setIsStopping(false)
      setStreamError(null)
      setStreamingMsgId(tempAssistantId)

      const controller = new AbortController()
      abortRef.current = controller

      try {
        await conversationsApi.sendMessageStream(
          conversationId,
          {
            content,
            ...(files.length > 0 ? { file_ids: files.map((f) => f.id) } : {}),
          },
          (evt) => applySseEvent(evt, tempAssistantId, tempUserId),
          controller.signal,
        )
        setIsStreaming(false)
        setIsStopping(false)
        setStreamingMsgId(null)
        void queryClient.invalidateQueries({ queryKey: ['conversations'] })
        void queryClient.invalidateQueries({ queryKey: ['conversation', conversationId] })
        if (files.length > 0) {
          void queryClient.invalidateQueries({ queryKey: ['files', conversationId] })
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === tempAssistantId || m.status === 'streaming'
                ? { ...m, status: 'stopped' }
                : m,
            ),
          )
        } else {
          const msg = err instanceof Error ? err.message : 'Stream interrupted.'
          setStreamError('Stream disconnected. Retry to load any missed messages.')
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === tempAssistantId || m.status === 'streaming' || m.status === 'pending'
                ? { ...m, status: 'error', error: msg }
                : m,
            ),
          )
        }
        setIsStreaming(false)
        setIsStopping(false)
        setStreamingMsgId(null)
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null
        }
      }
    },
    [
      activeModelId,
      activeProviderId,
      applySseEvent,
      conversationId,
      isStreaming,
      queryClient,
      setStreamError,
      user?.id,
    ],
  )

  const handleStop = useCallback(async () => {
    if (isStopping) return
    setIsStopping(true)
    const msgId = streamingMsgId
    if (msgId && !msgId.startsWith('temp-')) {
      try {
        await conversationsApi.stopMessage(conversationId, msgId)
      } catch {
        abortRef.current?.abort()
      }
      window.setTimeout(() => {
        if (abortRef.current) {
          abortRef.current.abort()
        }
      }, 2500)
    } else {
      abortRef.current?.abort()
    }
  }, [conversationId, isStopping, streamingMsgId])

  const handleApprovalDecision = useCallback(
    (
      messageId: string,
      toolCallId: string,
      _approvalId: string,
      decision: 'approved' | 'denied' | 'expired',
    ) => {
      setLocalMessages((prev) => {
        const exists = prev.some((m) => m.id === messageId)
        const base = exists
          ? prev
          : messages.filter((m) => m.id === messageId).concat(prev)
        return base.map((m) =>
          m.id === messageId
            ? {
                ...m,
                tool_calls: m.tool_calls.map((tc) =>
                  tc.id === toolCallId ? { ...tc, status: decision } : tc,
                ),
              }
            : m,
        )
      })
      void queryClient.invalidateQueries({ queryKey: ['approvals'] })
      void queryClient.invalidateQueries({ queryKey: ['messages', conversationId] })
    },
    [conversationId, messages, queryClient],
  )

  const maxUploadBytes =
    typeof adminSettings?.max_upload_bytes === 'number'
      ? adminSettings.max_upload_bytes
      : DEFAULT_MAX_UPLOAD_BYTES

  return (
    <AppShell
      title={conversation?.title || 'Chat'}
      onRetryConnection={() => void syncMissedMessages()}
      headerActions={
        <div className="hidden items-center gap-1.5 sm:flex">
          {conversation?.is_archived && <Badge tone="amber">Archived</Badge>}
          {activeModelId && (
            <Badge tone={conversation?.model_id_override ? 'indigo' : 'slate'}>
              {activeModelId}
              {conversation?.model_id_override ? ' (override)' : ''}
            </Badge>
          )}
        </div>
      }
      inspector={
        <Inspector
          conversation={conversation}
          bot={bot}
          onClose={() => useUiStore.getState().setInspectorOpen(false)}
        />
      }
    >
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto px-3 py-5 md:px-6">
          {loadingConvo || loadingMessages ? (
            <div className="flex h-full items-center justify-center">
              <Spinner label="Loading conversation…" className="h-6 w-6" />
            </div>
          ) : messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 text-center">
              <BotAvatar
                icon={bot?.avatar_icon}
                name={bot?.name ?? 'AnyBot'}
                className="h-12 w-12 rounded-2xl bg-indigo-100 text-xl dark:bg-indigo-950"
                iconClassName="h-6 w-6 text-indigo-500"
              />
              <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                {bot?.name ?? 'AnyBot'}
              </h2>
              <p className="max-w-sm text-xs text-slate-500 dark:text-slate-400">
                {bot?.description || 'Send a message below to start the conversation.'}
              </p>
            </div>
          ) : (
            <div className="mx-auto flex max-w-3xl flex-col gap-5">
              {messages.map((msg) => (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  botName={bot?.name ?? 'Assistant'}
                  botAvatar={bot?.avatar_icon}
                  botMap={botMap}
                  delegationsById={delegationsById}
                  onApprovalDecision={handleApprovalDecision}
                />
              ))}
              <div ref={scrollEndRef} />
            </div>
          )}
        </div>

        <Composer
          conversationId={conversationId}
          botId={conversation?.bot_id ?? undefined}
          botName={bot?.name ?? undefined}
          disabled={Boolean(conversation?.is_archived)}
          disabledReason="This conversation is archived and read-only."
          isStreaming={isStreaming}
          isStopping={isStopping}
          maxUploadBytes={maxUploadBytes}
          modelSupportsVision={modelSupportsVision}
          activeModelId={activeModelId}
          onSend={(content, files) => void handleSend(content, files)}
          onStop={() => void handleStop()}
        />
      </div>
    </AppShell>
  )
}
