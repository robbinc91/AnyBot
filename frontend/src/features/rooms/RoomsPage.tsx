import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  Crown,
  GitBranch,
  Loader2,
  Plus,
  Settings2,
  SkipForward,
  Square,
  Users,
  X,
  XCircle,
} from 'lucide-react'
import {
  adminApi,
  approvalsApi,
  botsApi,
  delegationsApi,
  roomsApi,
} from '../../api/endpoints'
import { ApiError } from '../../api/client'
import type {
  DelegationRecord,
  FileRecord,
  Message,
  SseEvent,
  SseTurnStartEvent,
  WorkflowStepEndStatus,
  WorkflowStepMode,
} from '../../types/api'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import { DEFAULT_MAX_UPLOAD_BYTES, formatRelativeTime } from '../../lib/format'
import {
  getBotAccent,
  getRoomLeaderBotId,
  mergeMessages,
  resolveParticipant,
  upsertToolCall,
} from '../../lib/rooms'
import { AppShell } from '../../components/layout/AppShell'
import { MessageBubble } from '../../components/chat/MessageBubble'
import { Composer } from '../../components/chat/Composer'
import { RoomModal } from '../../components/rooms/RoomModal'
import { RoomSettingsDrawer } from '../../components/rooms/RoomSettingsDrawer'
import { BotAvatar } from '../../components/common/BotAvatar'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Spinner } from '../../components/ui/Spinner'

export function RoomsPage() {
  const { roomId } = useParams<{ roomId?: string }>()
  if (!roomId) {
    return <RoomsIndexView />
  }
  return <RoomChatView key={roomId} roomId={roomId} />
}

function RoomsIndexView() {
  const navigate = useNavigate()
  const [createOpen, setCreateOpen] = useState(false)

  const { data: rooms = [], isLoading } = useQuery({
    queryKey: ['rooms'],
    queryFn: roomsApi.list,
  })
  const { data: bots = [] } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })

  const botMap = useMemo(() => new Map(bots.map((b) => [b.id, b])), [bots])

  return (
    <AppShell
      title="Group Rooms"
      headerActions={
        <Button size="sm" variant="primary" onClick={() => setCreateOpen(true)}>
          <Plus className="h-3.5 w-3.5" />
          New Room
        </Button>
      }
    >
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-4xl">
          {isLoading ? (
            <div className="flex h-64 items-center justify-center">
              <Spinner label="Loading rooms…" className="h-6 w-6" />
            </div>
          ) : rooms.length === 0 ? (
            <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-slate-50/60 px-6 py-16 text-center dark:border-slate-700 dark:bg-slate-900/40">
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-100 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-400">
                <Users className="h-6 w-6" />
              </div>
              <h2 className="mt-4 text-base font-semibold text-slate-900 dark:text-slate-100">
                Multi-Bot Group Rooms
              </h2>
              <p className="mt-1 max-w-md text-xs text-slate-500 dark:text-slate-400">
                Add 2 or more of your bots to a team led by a designated leader bot, with optional
                ordered workflows and @mentions.
              </p>
              <Button className="mt-5" variant="primary" onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" />
                Create your first room
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              {rooms.map((room) => {
                const participants = [...room.participants]
                  .sort((a, b) => a.position - b.position)
                  .map((p) => resolveParticipant(p, botMap))
                const leaderId = getRoomLeaderBotId(room)
                const leaderName = leaderId
                  ? participants.find((p) => p.bot_id === leaderId)?.name ?? null
                  : null
                return (
                  <button
                    key={room.id}
                    type="button"
                    onClick={() => navigate(`/rooms/${room.id}`)}
                    className="flex flex-col rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-xs transition-colors hover:border-indigo-400 hover:bg-indigo-50/20 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-indigo-700 dark:hover:bg-indigo-950/20"
                  >
                    <div className="flex w-full items-start justify-between gap-2">
                      <h3 className="truncate text-sm font-semibold text-slate-900 dark:text-slate-100">
                        {room.title}
                      </h3>
                      <span className="shrink-0 text-[10px] text-slate-400">
                        {room.last_message_at ? formatRelativeTime(room.last_message_at) : 'New'}
                      </span>
                    </div>

                    {room.room_instructions && (
                      <p className="mt-1 line-clamp-2 text-xs text-slate-500 dark:text-slate-400">
                        {room.room_instructions}
                      </p>
                    )}

                    <div className="mt-3 flex flex-wrap items-center gap-1.5">
                      <Badge tone="amber">
                        <Crown className="h-3 w-3" />
                        {leaderName ? `Leader: ${leaderName}` : 'Leader'}
                      </Badge>
                      <Badge tone="slate">Budget {room.workflow_max_turns ?? 20} turns</Badge>
                    </div>

                    <div className="mt-3 flex items-center gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
                      <div className="flex -space-x-1.5">
                        {participants.slice(0, 5).map((p, idx) => {
                          const accent = getBotAccent(p.bot_id, idx)
                          return (
                            <BotAvatar
                              key={p.bot_id}
                              icon={p.avatar_icon}
                              name={p.name}
                              className={`h-6 w-6 rounded-lg text-[10px] ring-2 ring-white dark:ring-slate-900 ${accent.avatar}`}
                              iconClassName="h-3.5 w-3.5"
                            />
                          )
                        })}
                      </div>
                      <span className="truncate text-[11px] text-slate-500 dark:text-slate-400">
                        {participants.map((p) => p.name).join(', ')}
                      </span>
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </div>
      </div>

      <RoomModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onSaved={(room) => navigate(`/rooms/${room.id}`)}
      />
    </AppShell>
  )
}

interface ActiveWorkflowStepState {
  step_index: number
  step_title: string
  mode: WorkflowStepMode
  bot_ids: string[]
  status: 'running' | WorkflowStepEndStatus
}

interface ActiveWorkflowState {
  workflow_id: string
  workflow_name: string
  total_steps: number
  steps: ActiveWorkflowStepState[]
  finished: boolean
}

function RoomChatView({ roomId }: { roomId: string }) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useAuthStore((s) => s.user)
  const isOnline = useUiStore((s) => s.isOnline)
  const setStreamError = useUiStore((s) => s.setStreamError)
  const setIsReconnecting = useUiStore((s) => s.setIsReconnecting)
  const pushToast = useUiStore((s) => s.pushToast)

  const [localMessages, setLocalMessages] = useState<Message[]>([])
  const [liveDelegations, setLiveDelegations] = useState<Record<string, DelegationRecord>>({})
  const [isStreaming, setIsStreaming] = useState(false)
  const [isStopping, setIsStopping] = useState(false)
  const [activeTurns, setActiveTurns] = useState<Record<string, SseTurnStartEvent>>({})
  const [activeWorkflow, setActiveWorkflow] = useState<ActiveWorkflowState | null>(null)
  const [roomNotices, setRoomNotices] = useState<string[]>([])
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [inlineRoomError, setInlineRoomError] = useState<{
    message: string
    kind: 'conflict' | 'insufficient_participants' | 'error'
  } | null>(null)

  const abortRef = useRef<AbortController | null>(null)
  const lastSeqRef = useRef(0)
  const lastRunSeqRef = useRef(0)
  const activeTurnsRef = useRef<Record<string, SseTurnStartEvent>>({})
  const lastTurnRef = useRef<SseTurnStartEvent | null>(null)
  const scrollEndRef = useRef<HTMLDivElement>(null)
  const prevOnlineRef = useRef(isOnline)
  const mountedRef = useRef(true)
  const didInitialReattachRef = useRef(false)

  const { data: bots = [] } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })
  const { data: adminSettings } = useQuery({
    queryKey: ['admin-settings'],
    queryFn: adminApi.getSettings,
    enabled: user?.role === 'admin',
    retry: false,
  })
  const { data: room, isLoading: loadingRoom } = useQuery({
    queryKey: ['room', roomId],
    queryFn: () => roomsApi.get(roomId),
  })
  const { data: initialMessages = [], isLoading: loadingMessages } = useQuery({
    queryKey: ['room-messages', roomId],
    queryFn: () => roomsApi.listMessages(roomId),
  })

  const rawMessages = useMemo(
    () => mergeMessages(initialMessages, localMessages),
    [initialMessages, localMessages],
  )

  const needsApprovalLookup = useMemo(
    () =>
      rawMessages.some((m) =>
        m.tool_calls?.some(
          (tc) =>
            (tc.status === 'awaiting_approval' || tc.status === 'pending') && !tc.approval_id,
        ),
      ),
    [rawMessages],
  )

  const hasDelegations = useMemo(
    () =>
      rawMessages.some((m) =>
        m.tool_calls?.some(
          (tc) => tc.name === 'delegate_to_bot' || tc.name === 'message_bot',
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

  const { data: serverDelegations = [] } = useQuery({
    queryKey: ['delegations', roomId],
    queryFn: () => delegationsApi.listByConversation(roomId),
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
          bot_id: tc.bot_id ?? approval.bot_id ?? null,
          bot_name: tc.bot_name ?? approval.bot_name ?? null,
        }
      })
      return changed ? { ...m, tool_calls: updated } : m
    })
  }, [rawMessages, pendingApprovals])

  const botMap = useMemo(() => new Map(bots.map((b) => [b.id, b])), [bots])

  const participants = useMemo(() => {
    if (!room) return []
    return [...room.participants]
      .sort((a, b) => a.position - b.position)
      .map((p) => resolveParticipant(p, botMap))
  }, [room, botMap])

  const participantIndexMap = useMemo(() => {
    const map = new Map<string, number>()
    participants.forEach((p, idx) => map.set(p.bot_id, idx))
    return map
  }, [participants])

  const mentionOptions = useMemo(
    () =>
      participants.map((p) => ({
        id: p.bot_id,
        name: p.name,
        avatar_icon: p.avatar_icon,
        description: p.description,
      })),
    [participants],
  )

  const maxSeq = useMemo(
    () => messages.reduce((acc, m) => Math.max(acc, m.seq ?? 0), 0),
    [messages],
  )

  useEffect(() => {
    lastSeqRef.current = maxSeq
  }, [maxSeq])

  const activeTurnList = useMemo(() => Object.values(activeTurns), [activeTurns])

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages.length, isStreaming, activeTurnList.length, activeWorkflow?.steps.length])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      abortRef.current?.abort()
      setStreamError(null)
    }
  }, [setStreamError])

  const applySseEvent = useCallback(
    (evt: SseEvent, tempUserId?: string) => {
      const targetSeq = evt.id ? Number(evt.id) : NaN
      if (Number.isFinite(targetSeq) && targetSeq > lastRunSeqRef.current) {
        lastRunSeqRef.current = targetSeq
      }

      switch (evt.event) {
        case 'turn_start': {
          lastTurnRef.current = evt.data
          activeTurnsRef.current = {
            ...activeTurnsRef.current,
            [evt.data.bot_id]: evt.data,
          }
          setActiveTurns((prev) => ({ ...prev, [evt.data.bot_id]: evt.data }))
          break
        }
        case 'workflow_start': {
          const d = evt.data
          setActiveWorkflow({
            workflow_id: d.workflow_id,
            workflow_name: d.workflow_name,
            total_steps: d.total_steps,
            steps: [],
            finished: false,
          })
          break
        }
        case 'workflow_step_start': {
          const d = evt.data
          setActiveWorkflow((prev) => {
            const base: ActiveWorkflowState = prev ?? {
              workflow_id: d.workflow_id,
              workflow_name: 'Workflow',
              total_steps: d.step_index + 1,
              steps: [],
              finished: false,
            }
            const nextStep: ActiveWorkflowStepState = {
              step_index: d.step_index,
              step_title: d.step_title,
              mode: d.mode,
              bot_ids: d.bot_ids,
              status: 'running',
            }
            const exists = base.steps.some((s) => s.step_index === d.step_index)
            const steps = exists
              ? base.steps.map((s) => (s.step_index === d.step_index ? nextStep : s))
              : [...base.steps, nextStep].sort((a, b) => a.step_index - b.step_index)
            return { ...base, steps }
          })
          break
        }
        case 'workflow_step_end': {
          const d = evt.data
          setActiveWorkflow((prev) => {
            if (!prev) return prev
            return {
              ...prev,
              steps: prev.steps.map((s) =>
                s.step_index === d.step_index ? { ...s, status: d.status } : s,
              ),
            }
          })
          break
        }
        case 'team_role_update': {
          const d = evt.data
          setLocalMessages((prev) =>
            prev.map((m) => (m.id === d.message_id ? { ...m, team_role: d.team_role } : m)),
          )
          break
        }
        case 'workspace_changed': {
          const d = evt.data
          if (d.entity === 'bot') {
            void queryClient.invalidateQueries({ queryKey: ['bots'] })
            void queryClient.invalidateQueries({ queryKey: ['rooms'] })
            void queryClient.invalidateQueries({ queryKey: ['room', roomId] })
          } else if (d.entity === 'room') {
            void queryClient.invalidateQueries({ queryKey: ['rooms'] })
            void queryClient.invalidateQueries({ queryKey: ['room', d.id] })
            void queryClient.invalidateQueries({ queryKey: ['room', roomId] })
          } else if (d.entity === 'workflow') {
            void queryClient.invalidateQueries({ queryKey: ['room-workflows'] })
            void queryClient.invalidateQueries({ queryKey: ['room', roomId] })
            void queryClient.invalidateQueries({ queryKey: ['rooms'] })
          }
          break
        }
        case 'message_start': {
          const d = evt.data
          if (typeof d.seq === 'number' && d.seq > lastSeqRef.current) {
            lastSeqRef.current = d.seq
          }
          const matchedTurn = d.bot_id ? activeTurnsRef.current[d.bot_id] : lastTurnRef.current
          const senderBotId = d.bot_id ?? matchedTurn?.bot_id ?? null
          const senderBotName = d.bot_name ?? matchedTurn?.bot_name ?? null
          const teamRole = d.team_role ?? matchedTurn?.team_role ?? null
          const workflowId = d.workflow_id ?? matchedTurn?.workflow_id ?? null
          const workflowStepIndex =
            d.workflow_step_index ?? matchedTurn?.workflow_step_index ?? null
          const workflowStepTitle =
            d.workflow_step_title ?? matchedTurn?.workflow_step_title ?? null
          setLocalMessages((prev) => {
            let next = tempUserId && d.user_message_id
              ? prev.map((m) => (m.id === tempUserId ? { ...m, id: d.user_message_id! } : m))
              : [...prev]
            const existingIdx = next.findIndex((m) => m.id === d.message_id)
            if (existingIdx >= 0) {
              next = next.map((m) =>
                m.id === d.message_id
                  ? {
                      ...m,
                      status: 'streaming' as const,
                      model_id: d.model_id ?? m.model_id,
                      provider_id: d.provider_id ?? m.provider_id,
                      notice: d.notice ?? m.notice,
                      seq: d.seq ?? m.seq,
                      sender_bot_id: senderBotId ?? m.sender_bot_id,
                      sender_bot_name: senderBotName ?? m.sender_bot_name,
                      team_role: teamRole ?? m.team_role,
                      workflow_id: workflowId ?? m.workflow_id,
                      workflow_step_index: workflowStepIndex ?? m.workflow_step_index,
                      workflow_step_title: workflowStepTitle ?? m.workflow_step_title,
                    }
                  : m,
              )
            } else {
              next.push({
                id: d.message_id,
                conversation_id: d.conversation_id || roomId,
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
                sender_bot_id: senderBotId,
                sender_bot_name: senderBotName,
                team_role: teamRole,
                workflow_id: workflowId,
                workflow_step_index: workflowStepIndex,
                workflow_step_title: workflowStepTitle,
              })
            }
            return next
          })
          break
        }
        case 'token': {
          const { message_id, delta, bot_id, bot_name } = evt.data
          const matchedTurn = bot_id ? activeTurnsRef.current[bot_id] : null
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === message_id
                ? {
                    ...m,
                    content: m.content + delta,
                    status: 'streaming',
                    sender_bot_id: m.sender_bot_id ?? bot_id ?? matchedTurn?.bot_id ?? null,
                    sender_bot_name:
                      m.sender_bot_name ?? bot_name ?? matchedTurn?.bot_name ?? null,
                  }
                : m,
            ),
          )
          break
        }
        case 'tool_call_start': {
          const d = evt.data
          setLocalMessages((prev) =>
            prev.map((m) =>
              m.id === d.message_id
                ? {
                    ...m,
                    tool_calls: upsertToolCall(m.tool_calls, {
                      id: d.tool_call_id,
                      name: d.name,
                      arguments: d.arguments,
                      status: 'running',
                      started_at: d.started_at ?? new Date().toISOString(),
                      bot_id: d.bot_id ?? m.sender_bot_id ?? null,
                      bot_name: d.bot_name ?? m.sender_bot_name ?? null,
                      delegation_id: d.delegation_id ?? null,
                      target_bot_id: d.target_bot_id ?? null,
                      target_bot_name: d.target_bot_name ?? null,
                      mode: d.mode ?? null,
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
              m.id === d.message_id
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
                      bot_id: d.bot_id ?? m.sender_bot_id ?? null,
                      bot_name: d.bot_name ?? m.sender_bot_name ?? null,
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
              m.id === d.message_id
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
                      bot_id: d.bot_id ?? m.sender_bot_id ?? null,
                      bot_name: d.bot_name ?? m.sender_bot_name ?? null,
                      delegation_id: d.delegation_id ?? null,
                      target_bot_id: d.target_bot_id ?? null,
                      target_bot_name: d.target_bot_name ?? null,
                      mode: d.mode ?? null,
                      delegation_status: d.delegation_status ?? null,
                    }),
                  }
                : m,
            ),
          )
          if (d.name === 'delegate_to_bot' || d.name === 'message_bot') {
            void queryClient.invalidateQueries({ queryKey: ['delegations', roomId] })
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
                parent_conversation_id: roomId,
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
          if (d.message_id) {
            setLocalMessages((prev) =>
              prev.map((m) => (m.id === d.message_id ? { ...m, notice: d.message } : m)),
            )
          } else if (d.message) {
            setRoomNotices((prev) => (prev.includes(d.message) ? prev : [...prev, d.message]))
          }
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
          let endedBotId: string | null = d.bot_id ?? null
          setLocalMessages((prev) =>
            prev.map((m) => {
              if (m.id !== d.message_id) return m
              if (!endedBotId && m.sender_bot_id) endedBotId = m.sender_bot_id
              return {
                ...m,
                status: finalStatus,
                usage: d.usage ?? m.usage,
                notice: d.notice ?? m.notice,
                team_role: d.team_role ?? m.team_role,
                workflow_id: d.workflow_id ?? m.workflow_id,
                workflow_step_index: d.workflow_step_index ?? m.workflow_step_index,
                workflow_step_title: d.workflow_step_title ?? m.workflow_step_title,
              }
            }),
          )
          if (endedBotId) {
            const key = endedBotId
            const nextTurns = { ...activeTurnsRef.current }
            delete nextTurns[key]
            activeTurnsRef.current = nextTurns
            setActiveTurns((prev) => {
              if (!(key in prev)) return prev
              const copy = { ...prev }
              delete copy[key]
              return copy
            })
          }
          break
        }
        case 'room_run_end': {
          const d = evt.data
          activeTurnsRef.current = {}
          lastTurnRef.current = null
          setActiveTurns({})
          setActiveWorkflow((prev) => (prev ? { ...prev, finished: true } : prev))
          setIsStreaming(false)
          setIsStopping(false)
          if (d.status === 'partial_error') {
            pushToast('Room run completed with partial errors from one or more bots.', 'warning')
          } else if (d.status === 'failed') {
            setInlineRoomError({
              kind: 'error',
              message: 'The room run failed. Please try sending your message again.',
            })
          }
          void queryClient.invalidateQueries({ queryKey: ['rooms'] })
          void queryClient.invalidateQueries({ queryKey: ['room-messages', roomId] })
          void queryClient.invalidateQueries({ queryKey: ['delegations', roomId] })
          break
        }
        case 'error': {
          const d = evt.data
          if (d.message_id) {
            setLocalMessages((prev) =>
              prev.map((m) =>
                m.id === d.message_id ? { ...m, status: 'error', error: d.message } : m,
              ),
            )
          } else {
            pushToast(d.message, 'error')
          }
          break
        }
      }
    },
    [pushToast, queryClient, roomId, user?.id],
  )

  const syncMissedMessages = useCallback(async () => {
    setIsReconnecting(true)
    setStreamError(null)
    try {
      const afterSeq = lastSeqRef.current > 0 ? lastSeqRef.current : undefined
      const missed = await roomsApi.listMessages(roomId, { after_seq: afterSeq })
      if (!mountedRef.current) return
      if (missed.length > 0) {
        setLocalMessages((prev) => mergeMessages(prev, missed))
      }

      const combined = mergeMessages(initialMessages, missed)
      const activeAssistant = combined.find(
        (m) => m.role === 'assistant' && (m.status === 'streaming' || m.status === 'pending'),
      )
      if (activeAssistant && !abortRef.current) {
        const controller = new AbortController()
        abortRef.current = controller
        setIsStreaming(true)
        const reattachSeq = lastRunSeqRef.current > 0 ? lastRunSeqRef.current : undefined
        await roomsApi.reattachStream(
          roomId,
          reattachSeq,
          (evt) => applySseEvent(evt),
          controller.signal,
        )
        if (mountedRef.current) {
          setIsStreaming(false)
          setIsStopping(false)
          activeTurnsRef.current = {}
          lastTurnRef.current = null
          setActiveTurns({})
        }
        abortRef.current = null
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      setStreamError('Connection lost while syncing room messages. Tap Retry to reconnect.')
    } finally {
      if (mountedRef.current) setIsReconnecting(false)
    }
  }, [applySseEvent, initialMessages, roomId, setIsReconnecting, setStreamError])

  // Re-attach once when opening a room with an already-active streaming message
  useEffect(() => {
    if (loadingMessages || didInitialReattachRef.current || abortRef.current) return
    const hasActive = initialMessages.some(
      (m) => m.role === 'assistant' && (m.status === 'streaming' || m.status === 'pending'),
    )
    if (!hasActive) return
    didInitialReattachRef.current = true
    const timer = window.setTimeout(() => {
      void syncMissedMessages()
    }, 0)
    return () => window.clearTimeout(timer)
  }, [initialMessages, loadingMessages, syncMissedMessages])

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
      const nextSeq = lastSeqRef.current + 1

      const userMsg: Message = {
        id: tempUserId,
        conversation_id: roomId,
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
      }

      setLocalMessages((prev) => [...prev, userMsg])
      setInlineRoomError(null)
      setActiveWorkflow(null)
      setRoomNotices([])
      setIsStreaming(true)
      setIsStopping(false)
      setStreamError(null)
      lastRunSeqRef.current = 0

      const controller = new AbortController()
      abortRef.current = controller

      try {
        await roomsApi.sendMessageStream(
          roomId,
          {
            content,
            ...(files.length > 0 ? { file_ids: files.map((f) => f.id) } : {}),
          },
          (evt) => applySseEvent(evt, tempUserId),
          controller.signal,
        )
        void queryClient.invalidateQueries({ queryKey: ['room-messages', roomId] })
        void queryClient.invalidateQueries({ queryKey: ['rooms'] })
        void queryClient.invalidateQueries({ queryKey: ['delegations', roomId] })
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (err instanceof ApiError && err.status === 409) {
          setLocalMessages((prev) => prev.filter((m) => m.id !== tempUserId))
          setInlineRoomError({
            kind: 'conflict',
            message:
              err.message ||
              'A room run is already active. Wait for it to finish or stop it before sending another message.',
          })
          return
        }
        if (err instanceof ApiError && err.status === 400) {
          setLocalMessages((prev) => prev.filter((m) => m.id !== tempUserId))
          setInlineRoomError({
            kind: 'insufficient_participants',
            message:
              err.message ||
              'This room has fewer than 2 participating bots. Add a bot in Participants settings to continue.',
          })
          return
        }
        const msg = err instanceof Error ? err.message : 'Room stream interrupted.'
        setStreamError(msg)
        pushToast(msg, 'error')
      } finally {
        if (mountedRef.current) {
          setIsStreaming(false)
          setIsStopping(false)
          activeTurnsRef.current = {}
          lastTurnRef.current = null
          setActiveTurns({})
        }
        abortRef.current = null
      }
    },
    [applySseEvent, isStreaming, pushToast, queryClient, roomId, setStreamError, user?.id],
  )

  const handleStop = useCallback(async () => {
    setIsStopping(true)
    abortRef.current?.abort()
    abortRef.current = null
    setLocalMessages((prev) =>
      prev.map((m) =>
        m.role === 'assistant' && (m.status === 'streaming' || m.status === 'pending')
          ? { ...m, status: 'stopped' }
          : m,
      ),
    )
    activeTurnsRef.current = {}
    lastTurnRef.current = null
    setActiveTurns({})
    setActiveWorkflow((prev) =>
      prev
        ? {
            ...prev,
            finished: true,
            steps: prev.steps.map((s) =>
              s.status === 'running' ? { ...s, status: 'stopped' } : s,
            ),
          }
        : prev,
    )
    try {
      const res = await roomsApi.stop(roomId)
      if (res?.active_message_id) {
        setLocalMessages((prev) =>
          prev.map((m) =>
            m.id === res.active_message_id ? { ...m, status: 'stopped' } : m,
          ),
        )
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to stop room turns.', 'error')
    } finally {
      if (mountedRef.current) {
        setIsStreaming(false)
        setIsStopping(false)
      }
    }
  }, [pushToast, roomId])

  const handleApprovalDecision = useCallback(
    (
      messageId: string,
      toolCallId: string,
      _approvalId: string,
      decision: 'approved' | 'denied' | 'expired',
    ) => {
      setLocalMessages((prev) => {
        const exists = prev.some((m) => m.id === messageId)
        const base = exists ? prev : messages.filter((m) => m.id === messageId).concat(prev)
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
      void queryClient.invalidateQueries({ queryKey: ['room-messages', roomId] })
    },
    [messages, queryClient, roomId],
  )

  const leaderBotId = getRoomLeaderBotId(room)
  const leaderName = useMemo(() => {
    if (!leaderBotId) return null
    return participants.find((p) => p.bot_id === leaderBotId)?.name ?? null
  }, [participants, leaderBotId])

  const maxUploadBytes =
    typeof adminSettings?.max_upload_bytes === 'number'
      ? adminSettings.max_upload_bytes
      : DEFAULT_MAX_UPLOAD_BYTES

  const unbubbledActiveTurns = useMemo(() => {
    if (activeTurnList.length === 0) return []
    const streamingBotIds = new Set(
      messages
        .filter(
          (m) =>
            m.role === 'assistant' && (m.status === 'streaming' || m.status === 'pending'),
        )
        .map((m) => m.sender_bot_id)
        .filter((id): id is string => Boolean(id)),
    )
    return activeTurnList.filter((t) => !streamingBotIds.has(t.bot_id))
  }, [activeTurnList, messages])

  return (
    <AppShell
      title={room?.title || 'Group Room'}
      onRetryConnection={() => void syncMissedMessages()}
      headerActions={
        <div className="flex items-center gap-1.5">
          {room && (
            <div className="hidden items-center gap-1.5 sm:flex">
              <div className="flex -space-x-1">
                {participants.slice(0, 4).map((p, idx) => {
                  const accent = getBotAccent(p.bot_id, idx)
                  return (
                    <BotAvatar
                      key={p.bot_id}
                      icon={p.avatar_icon}
                      name={p.name}
                      className={`h-6 w-6 rounded-lg text-[10px] ring-2 ring-white dark:ring-slate-950 ${accent.avatar}`}
                      iconClassName="h-3 w-3"
                    />
                  )
                })}
              </div>
              <Badge tone="amber">
                <Crown className="h-3 w-3" />
                {leaderName ? `Leader: ${leaderName}` : 'Leader'}
              </Badge>
            </div>
          )}
          {room && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setSettingsOpen((v) => !v)}
              aria-label="Room settings and participants"
            >
              <Settings2 className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Participants</span>
            </Button>
          )}
        </div>
      }
    >
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <div className="flex min-w-0 flex-1 flex-col">
          {activeTurnList.length > 0 && (
            <div
              data-testid="active-turn-banner"
              className="flex items-center justify-between gap-2 border-b border-indigo-100 bg-indigo-50/70 px-4 py-1.5 text-xs text-indigo-900 dark:border-indigo-900/60 dark:bg-indigo-950/40 dark:text-indigo-200"
            >
              <div className="flex min-w-0 items-center gap-2">
                <div className="flex -space-x-1">
                  {activeTurnList.slice(0, 3).map((turn) => (
                    <BotAvatar
                      key={turn.bot_id}
                      icon={turn.avatar_icon}
                      name={turn.bot_name}
                      className={`h-5 w-5 rounded-md text-[10px] ring-1 ring-white dark:ring-slate-900 ${
                        getBotAccent(turn.bot_id, participantIndexMap.get(turn.bot_id)).avatar
                      }`}
                      iconClassName="h-3 w-3"
                    />
                  ))}
                </div>
                <span className="truncate font-medium">
                  {activeTurnList.map((t) => t.bot_name).join(', ')}
                </span>
                <span className="shrink-0 text-[11px] opacity-80">
                  {activeTurnList.length > 1 ? 'are responding in parallel…' : 'is responding…'}
                </span>
              </div>
              <Badge tone="indigo">
                Turn {activeTurnList[activeTurnList.length - 1].turn_index}/
                {activeTurnList[activeTurnList.length - 1].max_turns}
              </Badge>
            </div>
          )}

          {activeWorkflow && (
            <div
              data-testid="workflow-progress"
              className="border-b border-slate-200 bg-slate-50/90 px-4 py-2 text-xs dark:border-slate-800 dark:bg-slate-900/80"
            >
              <div className="mx-auto flex max-w-3xl flex-col gap-1.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <GitBranch className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
                    <span className="truncate font-semibold text-slate-800 dark:text-slate-100">
                      {activeWorkflow.workflow_name}
                    </span>
                    <Badge tone={activeWorkflow.finished ? 'emerald' : 'indigo'}>
                      {activeWorkflow.steps.length}/{activeWorkflow.total_steps} steps
                    </Badge>
                  </div>
                  {activeWorkflow.finished && (
                    <button
                      type="button"
                      onClick={() => setActiveWorkflow(null)}
                      aria-label="Dismiss workflow progress"
                      className="rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>

                {activeWorkflow.steps.length > 0 && (
                  <ol className="flex flex-wrap gap-1.5">
                    {activeWorkflow.steps.map((step) => {
                      const stepBotNames = step.bot_ids
                        .map(
                          (id) =>
                            participants.find((p) => p.bot_id === id)?.name ??
                            botMap.get(id)?.name ??
                            'Bot',
                        )
                        .join(', ')
                      const tone =
                        step.status === 'completed'
                          ? 'emerald'
                          : step.status === 'failed'
                            ? 'rose'
                            : step.status === 'skipped' || step.status === 'stopped'
                              ? 'amber'
                              : 'sky'
                      return (
                        <li
                          key={step.step_index}
                          data-testid={`workflow-progress-step-${step.step_index}`}
                          data-step-status={step.status}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] dark:border-slate-700 dark:bg-slate-950"
                        >
                          {step.status === 'running' ? (
                            <Loader2 className="h-3 w-3 animate-spin text-sky-500" />
                          ) : step.status === 'completed' ? (
                            <CheckCircle2 className="h-3 w-3 text-emerald-500" />
                          ) : step.status === 'failed' ? (
                            <XCircle className="h-3 w-3 text-rose-500" />
                          ) : step.status === 'skipped' ? (
                            <SkipForward className="h-3 w-3 text-amber-500" />
                          ) : (
                            <Square className="h-2.5 w-2.5 fill-current text-amber-500" />
                          )}
                          <span className="font-medium text-slate-800 dark:text-slate-100">
                            Step {step.step_index + 1}: {step.step_title}
                          </span>
                          <Badge tone={step.mode === 'parallel' ? 'sky' : 'slate'} className="px-1.5 py-0 text-[9px]">
                            {step.mode}
                          </Badge>
                          {stepBotNames && (
                            <span className="text-[10px] text-slate-500 dark:text-slate-400">
                              ({stepBotNames})
                            </span>
                          )}
                          <Badge tone={tone} className="px-1.5 py-0 text-[9px]">
                            {step.status}
                          </Badge>
                        </li>
                      )
                    })}
                  </ol>
                )}
              </div>
            </div>
          )}

          <div className="flex-1 overflow-y-auto px-3 py-5 md:px-6">
            {loadingRoom || loadingMessages ? (
              <div className="flex h-full items-center justify-center">
                <Spinner label="Loading room…" className="h-6 w-6" />
              </div>
            ) : messages.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
                <div className="flex -space-x-2">
                  {participants.slice(0, 5).map((p, idx) => {
                    const accent = getBotAccent(p.bot_id, idx)
                    return (
                      <BotAvatar
                        key={p.bot_id}
                        icon={p.avatar_icon}
                        name={p.name}
                        className={`h-10 w-10 rounded-xl text-base ring-2 ring-white dark:ring-slate-950 ${accent.avatar}`}
                        iconClassName="h-5 w-5"
                      />
                    )
                  })}
                </div>
                <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                  {room?.title}
                </h2>
                <p className="max-w-md text-xs text-slate-500 dark:text-slate-400">
                  Send a message to{' '}
                  {leaderName ? `${leaderName} (team leader)` : 'the team leader'}, or type{' '}
                  <code className="rounded bg-slate-100 px-1 py-0.5 font-mono dark:bg-slate-800">@</code>{' '}
                  to ask the leader to involve specific members.
                </p>
              </div>
            ) : (
              <div className="mx-auto flex max-w-3xl flex-col gap-5">
                {messages.map((msg) => {
                  const senderId = msg.sender_bot_id ?? null
                  const idx = senderId ? participantIndexMap.get(senderId) : undefined
                  const senderParticipant = senderId
                    ? participants.find((p) => p.bot_id === senderId)
                    : undefined
                  const senderBot = senderId ? botMap.get(senderId) : undefined
                  const resolvedName =
                    msg.sender_bot_name || senderParticipant?.name || senderBot?.name || 'Bot'
                  const resolvedAvatar =
                    senderParticipant?.avatar_icon ?? senderBot?.avatar_icon ?? null
                  const accent =
                    msg.role === 'assistant' ? getBotAccent(senderId, idx) : undefined

                  return (
                    <MessageBubble
                      key={msg.id}
                      message={msg}
                      botName={resolvedName}
                      botAvatar={resolvedAvatar}
                      botAccent={accent}
                      showBotBadge={msg.role === 'assistant'}
                      isLeader={Boolean(senderId && senderId === leaderBotId)}
                      botMap={botMap}
                      delegationsById={delegationsById}
                      onApprovalDecision={handleApprovalDecision}
                    />
                  )
                })}

                {roomNotices.map((note, idx) => (
                  <div
                    key={idx}
                    role="note"
                    data-testid="room-notice"
                    className="mx-auto flex max-w-2xl items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/70 dark:bg-amber-950/50 dark:text-amber-200"
                  >
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{note}</span>
                  </div>
                ))}

                {unbubbledActiveTurns.map((turn) => (
                  <div
                    key={turn.bot_id}
                    className="flex items-center gap-2.5 text-xs text-slate-500 dark:text-slate-400"
                  >
                    <BotAvatar
                      icon={turn.avatar_icon}
                      name={turn.bot_name}
                      className={`h-7 w-7 rounded-xl text-xs ${
                        getBotAccent(turn.bot_id, participantIndexMap.get(turn.bot_id)).avatar
                      }`}
                      iconClassName="h-3.5 w-3.5"
                    />
                    <span>
                      <strong>{turn.bot_name}</strong> is thinking…
                    </span>
                  </div>
                ))}

                <div ref={scrollEndRef} />
              </div>
            )}
          </div>

          {inlineRoomError && (
            <div
              role="alert"
              data-testid="room-inline-error"
              data-error-kind={inlineRoomError.kind}
              className="mx-3 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-100 md:mx-6"
            >
              <div className="flex min-w-0 items-center gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                <span>{inlineRoomError.message}</span>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                {inlineRoomError.kind === 'conflict' && (
                  <Button
                    type="button"
                    size="sm"
                    variant="danger"
                    onClick={() => {
                      setInlineRoomError(null)
                      void handleStop()
                    }}
                  >
                    <Square className="h-3 w-3 fill-current" />
                    Stop active run
                  </Button>
                )}
                {inlineRoomError.kind === 'insufficient_participants' && (
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setSettingsOpen(true)
                      setInlineRoomError(null)
                    }}
                  >
                    <Users className="h-3 w-3" />
                    Add bots
                  </Button>
                )}
                <button
                  type="button"
                  onClick={() => setInlineRoomError(null)}
                  aria-label="Dismiss error"
                  className="rounded p-1 text-amber-700 hover:bg-amber-100 dark:text-amber-300 dark:hover:bg-amber-900/60"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}

          <Composer
            conversationId={roomId}
            placeholder={
              room
                ? `Message ${room.title}… (type @ to mention a bot)`
                : 'Message room…'
            }
            mentionBots={mentionOptions}
            isStreaming={isStreaming}
            isStopping={isStopping}
            maxUploadBytes={maxUploadBytes}
            onSend={(content, files) => void handleSend(content, files)}
            onStop={() => void handleStop()}
          />
        </div>

        {/* Desktop room settings drawer */}
        {room && settingsOpen && (
          <div className="hidden w-80 shrink-0 lg:block">
            <RoomSettingsDrawer
              room={room}
              bots={bots}
              onClose={() => setSettingsOpen(false)}
              onDeleted={() => navigate('/rooms')}
            />
          </div>
        )}
      </div>

      {/* Mobile / tablet room settings drawer */}
      {room && settingsOpen && (
        <div
          className="fixed inset-0 z-40 flex justify-end lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Room settings"
        >
          <div
            className="fixed inset-0 bg-slate-950/60"
            onClick={() => setSettingsOpen(false)}
          />
          <div className="relative z-10 h-full w-80 max-w-[88vw] shadow-2xl">
            <RoomSettingsDrawer
              room={room}
              bots={bots}
              onClose={() => setSettingsOpen(false)}
              onDeleted={() => navigate('/rooms')}
            />
          </div>
        </div>
      )}
    </AppShell>
  )
}
