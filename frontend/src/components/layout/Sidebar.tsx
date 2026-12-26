import { useRef, useState } from 'react'
import { NavLink, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Archive,
  Bot as BotIcon,
  Brain,
  Check,
  Clock,
  Cpu,
  LogOut,
  MessageSquare,
  Pencil,
  Plug,
  Plus,
  Search,
  Shield,
  Trash2,
  User as UserIcon,
  Users,
  X,
} from 'lucide-react'
import { authApi, botsApi, conversationsApi, roomsApi } from '../../api/endpoints'
import { RoomModal } from '../rooms/RoomModal'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import { formatRelativeTime } from '../../lib/format'
import { ThemeToggle } from '../ui/ThemeToggle'
import { botOptionLabel } from '../../lib/botAvatar'

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const navigate = useNavigate()
  const { conversationId, roomId } = useParams<{ conversationId?: string; roomId?: string }>()
  const queryClient = useQueryClient()
  const user = useAuthStore((s) => s.user)
  const clearSession = useAuthStore((s) => s.clearSession)
  const pushToast = useUiStore((s) => s.pushToast)

  const [search, setSearch] = useState('')
  const [showArchived, setShowArchived] = useState(false)
  // Bot chosen in the selector, tagged with the route it was chosen on, so a choice
  // never leaks into a different conversation the user navigates to afterwards.
  const [botChoice, setBotChoice] = useState<{ routeId: string | null; botId: string } | null>(
    null,
  )
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editingTitle, setEditingTitle] = useState('')
  const [createRoomOpen, setCreateRoomOpen] = useState(false)

  const { data: roomsData } = useQuery({
    queryKey: ['rooms'],
    queryFn: roomsApi.list,
    retry: false,
  })
  const rooms = Array.isArray(roomsData) ? roomsData : []

  const { data: bots = [] } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })

  const { data: conversations = [], isLoading: loadingConvos } = useQuery({
    queryKey: ['conversations', { q: search.trim(), archived: showArchived }],
    queryFn: () =>
      conversationsApi.list({
        q: search.trim() || undefined,
        archived: showArchived,
      }),
  })

  // The conversation currently open in the chat pane (shares ChatPage's cache entry).
  const { data: openConversation } = useQuery({
    queryKey: ['conversation', conversationId],
    queryFn: () => conversationsApi.get(conversationId!),
    enabled: Boolean(conversationId),
  })
  const openConversationBotId = openConversation?.bot_id ?? null

  const routeId = conversationId ?? null
  const chosenBotId = botChoice && botChoice.routeId === routeId ? botChoice.botId : ''
  const setSelectedBotId = (botId: string) => setBotChoice({ routeId, botId })

  const defaultBot = bots.find((b) => b.is_default) ?? bots[0]
  // While a conversation is open, the selector reflects that conversation's bot (the bot
  // messages are actually sent to) unless the user just picked another bot here.
  const activeBotId = conversationId
    ? chosenBotId || openConversationBotId || defaultBot?.id || ''
    : chosenBotId || defaultBot?.id || ''

  const createConvoMutation = useMutation({
    mutationFn: (botId: string) => conversationsApi.create({ bot_id: botId }),
    onSuccess: (convo) => {
      const abandonedId = abandonedEmptyIdRef.current
      abandonedEmptyIdRef.current = null
      if (abandonedId && abandonedId !== convo.id) {
        // Best-effort cleanup of the unused empty draft from the previous bot.
        conversationsApi
          .delete(abandonedId)
          .catch(() => undefined)
          .finally(() => {
            void queryClient.invalidateQueries({ queryKey: ['conversations'] })
          })
      }
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
      navigate(`/c/${convo.id}`)
      onNavigate?.()
    },
    onError: (err: unknown) => {
      abandonedEmptyIdRef.current = null
      // Revert the selector to the bot that still owns the open conversation.
      if (openConversationBotId) setSelectedBotId(openConversationBotId)
      pushToast(err instanceof Error ? err.message : 'Failed to create conversation.', 'error')
    },
  })

  const renameMutation = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      conversationsApi.update(id, { title }),
    onSuccess: () => {
      setEditingId(null)
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to rename conversation.', 'error')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => conversationsApi.delete(id),
    onSuccess: (_, id) => {
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
      if (conversationId === id) {
        navigate('/')
      }
      pushToast('Conversation deleted.', 'info')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to delete conversation.', 'error')
    },
  })

  // Empty "New conversation" left behind when the user switches bots before sending.
  const abandonedEmptyIdRef = useRef<string | null>(null)

  const handleBotChange = (nextBotId: string) => {
    setSelectedBotId(nextBotId)
    if (!conversationId || !nextBotId) return
    // Loaded and already owned by the chosen bot: nothing to switch.
    if (openConversation && openConversationBotId === nextBotId) return

    // The open conversation belongs to a different bot. Switch the active context to a
    // fresh conversation for the newly selected bot so messages never silently go to
    // the previous bot.
    const isEmptyDraft =
      Boolean(openConversation) &&
      !openConversation?.last_message_at &&
      openConversation?.title === 'New conversation'
    abandonedEmptyIdRef.current = isEmptyDraft ? conversationId : null
    createConvoMutation.mutate(nextBotId)
  }

  const handleNewChat = () => {
    if (!activeBotId) {
      navigate('/bots')
      onNavigate?.()
      pushToast('Create a bot first to start chatting.', 'warning')
      return
    }
    createConvoMutation.mutate(activeBotId)
  }

  const handleLogout = async () => {
    try {
      await authApi.logout()
    } catch {
      // ignore logout errors; clear local session regardless
    }
    clearSession()
    queryClient.clear()
    navigate('/login')
  }

  const botMap = new Map(bots.map((b) => [b.id, b]))

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-xs font-medium transition-colors ${
      isActive
        ? 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/80 dark:hover:text-slate-100'
    }`

  return (
    <div className="flex h-full flex-col bg-slate-50 dark:bg-slate-900/95">
      {/* Brand header */}
      <div className="flex items-center justify-between border-b border-slate-200 px-3 py-3 dark:border-slate-800">
        <NavLink
          to="/"
          onClick={onNavigate}
          className="flex items-center gap-2 font-semibold text-slate-900 dark:text-slate-100"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-600 text-xs font-bold text-white shadow-sm">
            A
          </span>
          <span className="text-sm tracking-tight">AnyBot</span>
        </NavLink>
        <ThemeToggle />
      </div>

      {/* New Chat & Bot selector */}
      <div className="space-y-2 border-b border-slate-200 p-3 dark:border-slate-800">
        {bots.length > 0 && (
          <select
            aria-label="Select bot for new conversation"
            value={activeBotId}
            onChange={(e) => handleBotChange(e.target.value)}
            disabled={createConvoMutation.isPending}
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          >
            {bots.map((b) => (
              <option key={b.id} value={b.id}>
                {botOptionLabel(b)}
              </option>
            ))}
          </select>
        )}
        <button
          type="button"
          onClick={handleNewChat}
          disabled={createConvoMutation.isPending}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-indigo-700 disabled:opacity-60 dark:bg-indigo-500 dark:hover:bg-indigo-600"
        >
          <Plus className="h-4 w-4" />
          New chat
        </button>
      </div>

      {/* Conversation search & archive toggle */}
      <div className="px-3 pt-3 pb-2">
        <div className="relative">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search conversations…"
            aria-label="Search conversations"
            className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pr-2.5 pl-8 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          />
        </div>
        <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500 dark:text-slate-400">
          <span className="font-medium uppercase tracking-wide">
            {showArchived ? 'Archived' : 'Chats'}
          </span>
          <button
            type="button"
            onClick={() => setShowArchived((v) => !v)}
            className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 transition-colors hover:bg-slate-200/70 dark:hover:bg-slate-800 ${
              showArchived ? 'text-indigo-600 dark:text-indigo-400 font-semibold' : ''
            }`}
          >
            <Archive className="h-3 w-3" />
            {showArchived ? 'Show active' : 'Archived'}
          </button>
        </div>
      </div>

      {/* Conversation list */}
      <nav
        aria-label="Conversations"
        className="flex-1 overflow-y-auto px-2 pb-2"
      >
        {loadingConvos ? (
          <p className="px-2 py-4 text-center text-xs text-slate-400">Loading…</p>
        ) : conversations.length === 0 ? (
          <p className="px-2 py-6 text-center text-xs text-slate-400">
            {search
              ? 'No matching conversations'
              : showArchived
                ? 'No archived conversations'
                : 'Start a new chat above'}
          </p>
        ) : (
          <ul className="space-y-0.5">
            {conversations.map((convo) => {
              const bot = convo.bot_id ? botMap.get(convo.bot_id) : undefined
              const isEditing = editingId === convo.id
              const isActive = conversationId === convo.id
              return (
                <li key={convo.id} className="group relative">
                  {isEditing ? (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault()
                        const trimmed = editingTitle.trim()
                        if (trimmed) renameMutation.mutate({ id: convo.id, title: trimmed })
                      }}
                      className="flex items-center gap-1 rounded-lg bg-white px-2 py-1 ring-1 ring-indigo-500 dark:bg-slate-950"
                    >
                      <input
                        type="text"
                        autoFocus
                        value={editingTitle}
                        onChange={(e) => setEditingTitle(e.target.value)}
                        aria-label="Rename conversation"
                        className="min-w-0 flex-1 bg-transparent text-xs text-slate-900 focus:outline-none dark:text-slate-100"
                      />
                      <button
                        type="submit"
                        aria-label="Save title"
                        className="rounded p-0.5 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-950"
                      >
                        <Check className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingId(null)}
                        aria-label="Cancel rename"
                        className="rounded p-0.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </form>
                  ) : (
                    <div
                      className={`flex items-center rounded-lg pr-1 transition-colors ${
                        isActive
                          ? 'bg-indigo-50 text-indigo-900 dark:bg-indigo-950/70 dark:text-indigo-100'
                          : 'text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800/70'
                      }`}
                    >
                      <NavLink
                        to={`/c/${convo.id}`}
                        onClick={onNavigate}
                        className="flex min-w-0 flex-1 items-start gap-2 px-2.5 py-2"
                      >
                        <MessageSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 opacity-60" />
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-xs font-medium">{convo.title}</div>
                          <div className="truncate text-[10px] text-slate-500 dark:text-slate-400">
                            {convo.is_archived
                              ? 'Archived'
                              : (bot?.name ?? 'Deleted bot')}
                            {convo.last_message_at
                              ? ` · ${formatRelativeTime(convo.last_message_at)}`
                              : ''}
                          </div>
                        </div>
                      </NavLink>
                      <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingId(convo.id)
                            setEditingTitle(convo.title)
                          }}
                          aria-label={`Rename ${convo.title}`}
                          className="rounded p-1 text-slate-500 hover:bg-slate-200 hover:text-slate-900 dark:hover:bg-slate-700 dark:hover:text-white"
                        >
                          <Pencil className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            if (window.confirm(`Delete conversation "${convo.title}"?`)) {
                              deleteMutation.mutate(convo.id)
                            }
                          }}
                          aria-label={`Delete ${convo.title}`}
                          className="rounded p-1 text-slate-500 hover:bg-rose-100 hover:text-rose-600 dark:hover:bg-rose-950 dark:hover:text-rose-400"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </nav>

      {/* Group Rooms section */}
      <div className="border-t border-slate-200 px-2 pt-2 pb-1.5 dark:border-slate-800">
        <div className="mb-1 flex items-center justify-between px-1.5 text-[11px] font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
          <span>Rooms</span>
          <button
            type="button"
            onClick={() => setCreateRoomOpen(true)}
            aria-label="New group room"
            title="New group room"
            className="rounded p-0.5 text-slate-500 transition-colors hover:bg-slate-200 hover:text-indigo-600 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-indigo-400"
          >
            <Plus className="h-3.5 w-3.5" />
          </button>
        </div>
        {rooms.length === 0 ? (
          <button
            type="button"
            onClick={() => setCreateRoomOpen(true)}
            className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[11px] text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800/70 dark:hover:text-slate-200"
          >
            <Users className="h-3.5 w-3.5 opacity-70" />
            <span>Create a group room…</span>
          </button>
        ) : (
          <ul className="max-h-32 space-y-0.5 overflow-y-auto">
            {rooms.map((room) => (
              <li key={room.id}>
                <NavLink
                  to={`/rooms/${room.id}`}
                  onClick={onNavigate}
                  className={`flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-xs transition-colors ${
                    roomId === room.id
                      ? 'bg-indigo-50 font-medium text-indigo-900 dark:bg-indigo-950/70 dark:text-indigo-100'
                      : 'text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800/70'
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <Users className="h-3.5 w-3.5 shrink-0 opacity-60" />
                    <span className="truncate">{room.title}</span>
                  </span>
                  <span className="shrink-0 text-[10px] text-slate-400">
                    {room.participants.length}
                  </span>
                </NavLink>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Primary navigation */}
      <div className="space-y-0.5 border-t border-slate-200 p-2 dark:border-slate-800">
        <NavLink to="/rooms" onClick={onNavigate} className={navLinkClass}>
          <Users className="h-4 w-4" />
          Rooms
        </NavLink>
        <NavLink to="/bots" onClick={onNavigate} className={navLinkClass}>
          <BotIcon className="h-4 w-4" />
          Bots
        </NavLink>
        <NavLink to="/memories" onClick={onNavigate} className={navLinkClass}>
          <Brain className="h-4 w-4" />
          Memories
        </NavLink>
        <NavLink to="/routines" onClick={onNavigate} className={navLinkClass}>
          <Clock className="h-4 w-4" />
          Routines
        </NavLink>
        <NavLink to="/mcp" onClick={onNavigate} className={navLinkClass}>
          <Plug className="h-4 w-4" />
          MCP
        </NavLink>
        <NavLink to="/providers" onClick={onNavigate} className={navLinkClass}>
          <Cpu className="h-4 w-4" />
          LLM Providers
        </NavLink>
        {user?.role === 'admin' && (
          <NavLink to="/admin" onClick={onNavigate} className={navLinkClass}>
            <Shield className="h-4 w-4" />
            Admin
          </NavLink>
        )}
        <NavLink to="/profile" onClick={onNavigate} className={navLinkClass}>
          <UserIcon className="h-4 w-4" />
          Profile
        </NavLink>
      </div>

      <RoomModal
        open={createRoomOpen}
        onClose={() => setCreateRoomOpen(false)}
        onSaved={(room) => {
          navigate(`/rooms/${room.id}`)
          onNavigate?.()
        }}
      />

      {/* User footer */}
      {user && (
        <div className="flex items-center justify-between gap-2 border-t border-slate-200 px-3 py-2.5 dark:border-slate-800">
          <div className="min-w-0">
            <div className="truncate text-xs font-semibold text-slate-800 dark:text-slate-100">
              {user.username}
            </div>
            <div className="truncate text-[10px] text-slate-500 dark:text-slate-400">
              {user.email}
            </div>
          </div>
          <button
            type="button"
            onClick={() => void handleLogout()}
            aria-label="Sign out"
            title="Sign out"
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-200 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  )
}
