import type { FormEvent } from 'react'
import { useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Crown, Plus, Trash2, UserMinus, Users, X } from 'lucide-react'
import { roomsApi } from '../../api/endpoints'
import type { Bot, Room, RoomRoutingMode } from '../../types/api'
import { getBotAccent, resolveParticipant } from '../../lib/rooms'
import { useUiStore } from '../../stores/uiStore'
import { BotAvatar } from '../common/BotAvatar'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { FieldError, Input, Label, Select, Textarea } from '../ui/Input'
import { Modal } from '../ui/Modal'

export interface RoomSettingsDrawerProps {
  room: Room
  bots: Bot[]
  onClose: () => void
  onDeleted: () => void
}

export function RoomSettingsDrawer({
  room,
  bots,
  onClose,
  onDeleted,
}: RoomSettingsDrawerProps) {
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const [title, setTitle] = useState(room.title)
  const [instructions, setInstructions] = useState(room.room_instructions ?? '')
  const [routingMode, setRoutingMode] = useState<RoomRoutingMode>(room.routing_mode)
  const [coordinatorBotId, setCoordinatorBotId] = useState(room.coordinator_bot_id ?? '')
  const [maxBotTurns, setMaxBotTurns] = useState(room.max_bot_turns)
  const [botToAdd, setBotToAdd] = useState('')
  const [settingsError, setSettingsError] = useState<string | null>(null)
  const [participantError, setParticipantError] = useState<string | null>(null)
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)

  const botMap = useMemo(() => new Map(bots.map((b) => [b.id, b])), [bots])

  const resolvedParticipants = useMemo(
    () =>
      [...room.participants]
        .sort((a, b) => a.position - b.position)
        .map((p) => resolveParticipant(p, botMap)),
    [room.participants, botMap],
  )

  const availableBots = useMemo(() => {
    const memberSet = new Set(room.participants.map((p) => p.bot_id))
    return bots.filter((b) => !memberSet.has(b.id))
  }, [bots, room.participants])

  const effectiveCoordinatorId = useMemo(() => {
    if (routingMode !== 'coordinator') return ''
    if (coordinatorBotId && room.participants.some((p) => p.bot_id === coordinatorBotId)) {
      return coordinatorBotId
    }
    return resolvedParticipants[0]?.bot_id ?? ''
  }, [coordinatorBotId, resolvedParticipants, room.participants, routingMode])

  const updateRoomMutation = useMutation({
    mutationFn: () => {
      const clampedTurns = Math.min(10, Math.max(1, Math.round(Number(maxBotTurns) || 5)))
      return roomsApi.update(room.id, {
        title: title.trim(),
        room_instructions: instructions.trim() || null,
        routing_mode: routingMode,
        coordinator_bot_id: routingMode === 'coordinator' ? effectiveCoordinatorId || null : null,
        max_bot_turns: clampedTurns,
      })
    },
    onSuccess: (updated) => {
      queryClient.setQueryData(['room', room.id], updated)
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      setSettingsError(null)
      pushToast('Room settings saved.', 'success')
    },
    onError: (err: unknown) => {
      setSettingsError(err instanceof Error ? err.message : 'Failed to update room settings.')
    },
  })

  const addParticipantMutation = useMutation({
    mutationFn: (botId: string) => roomsApi.addParticipant(room.id, botId),
    onSuccess: (updated) => {
      queryClient.setQueryData(['room', room.id], updated)
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      setBotToAdd('')
      setParticipantError(null)
      pushToast('Bot added to room.', 'success')
    },
    onError: (err: unknown) => {
      setParticipantError(err instanceof Error ? err.message : 'Failed to add bot.')
    },
  })

  const removeParticipantMutation = useMutation({
    mutationFn: (botId: string) => roomsApi.removeParticipant(room.id, botId),
    onSuccess: (updated, removedBotId) => {
      queryClient.setQueryData(['room', room.id], updated)
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      setParticipantError(null)
      if (room.coordinator_bot_id === removedBotId) {
        const nextCoord = updated.coordinator_bot_id ?? updated.participants[0]?.bot_id ?? ''
        setCoordinatorBotId(nextCoord)
        pushToast('Bot removed. Coordinator updated to a remaining participant.', 'info')
      } else {
        pushToast('Bot removed from room. Message history preserved.', 'info')
      }
    },
    onError: (err: unknown) => {
      setParticipantError(err instanceof Error ? err.message : 'Failed to remove bot.')
    },
  })

  const deleteRoomMutation = useMutation({
    mutationFn: () => roomsApi.delete(room.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      setConfirmDeleteOpen(false)
      pushToast('Room deleted.', 'info')
      onDeleted()
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to delete room.', 'error')
    },
  })

  const handleSaveSettings = (e: FormEvent) => {
    e.preventDefault()
    setSettingsError(null)
    if (!title.trim()) {
      setSettingsError('Room title is required.')
      return
    }
    if (!Number.isFinite(Number(maxBotTurns)) || Number(maxBotTurns) < 1 || Number(maxBotTurns) > 10) {
      setSettingsError('Max bot turns must be between 1 and 10.')
      return
    }
    updateRoomMutation.mutate()
  }

  const canRemove = resolvedParticipants.length > 2

  return (
    <aside
      aria-label="Room participants and settings"
      className="flex h-full flex-col border-l border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900/95"
    >
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <div className="flex items-center gap-2">
          <Users className="h-4 w-4 text-indigo-500" />
          <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-200">
            Room Settings
          </h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close room settings"
          className="rounded-lg p-1 text-slate-500 hover:bg-slate-200 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto p-4">
        {/* Participants */}
        <section className="space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Participants ({resolvedParticipants.length})
            </h3>
            {!canRemove && (
              <span className="text-[10px] text-amber-700 dark:text-amber-400">Min 2 bots</span>
            )}
          </div>

          <ul className="space-y-2">
            {resolvedParticipants.map((p, idx) => {
              const accent = getBotAccent(p.bot_id, idx)
              const isCoordinator =
                room.routing_mode === 'coordinator' && room.coordinator_bot_id === p.bot_id
              return (
                <li
                  key={p.bot_id}
                  data-testid={`room-participant-${p.bot_id}`}
                  className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <BotAvatar
                      icon={p.avatar_icon}
                      name={p.name}
                      className={`h-7 w-7 rounded-lg text-xs ${accent.avatar}`}
                      iconClassName="h-3.5 w-3.5"
                    />
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate text-xs font-semibold text-slate-900 dark:text-slate-100">
                          {p.name}
                        </span>
                        {isCoordinator && (
                          <Badge tone="amber" className="px-1.5 py-0 text-[9px]">
                            <Crown className="h-2.5 w-2.5" />
                            Lead
                          </Badge>
                        )}
                      </div>
                      <div className="truncate text-[10px] text-slate-500 dark:text-slate-400">
                        Position {idx + 1}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={!canRemove || removeParticipantMutation.isPending}
                    onClick={() => removeParticipantMutation.mutate(p.bot_id)}
                    aria-label={`Remove ${p.name}`}
                    title={
                      canRemove
                        ? `Remove ${p.name} from room`
                        : 'A room must have at least 2 participants'
                    }
                    className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-rose-50 hover:text-rose-600 disabled:cursor-not-allowed disabled:opacity-35 dark:hover:bg-rose-950 dark:hover:text-rose-400"
                  >
                    <UserMinus className="h-3.5 w-3.5" />
                  </button>
                </li>
              )
            })}
          </ul>

          {availableBots.length > 0 && (
            <div className="flex items-center gap-2 pt-1">
              <Select
                aria-label="Select bot to add"
                value={botToAdd}
                onChange={(e) => setBotToAdd(e.target.value)}
                className="flex-1 text-xs"
              >
                <option value="">Add a bot…</option>
                {availableBots.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </Select>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                disabled={!botToAdd || addParticipantMutation.isPending}
                onClick={() => {
                  if (botToAdd) addParticipantMutation.mutate(botToAdd)
                }}
              >
                <Plus className="h-3.5 w-3.5" />
                Add
              </Button>
            </div>
          )}

          <FieldError message={participantError} />
          <p className="text-[10px] text-slate-500 dark:text-slate-400">
            Adding or removing participants preserves existing room history.
          </p>
        </section>

        {/* Settings form */}
        <form
          onSubmit={handleSaveSettings}
          className="space-y-3 border-t border-slate-200 pt-4 dark:border-slate-800"
        >
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Settings &amp; Routing
          </h3>

          <div>
            <Label htmlFor="drawer-room-title">Title</Label>
            <Input
              id="drawer-room-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="mt-1"
            />
          </div>

          <div>
            <Label htmlFor="drawer-room-instructions">Room instructions</Label>
            <Textarea
              id="drawer-room-instructions"
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              rows={3}
              placeholder="Optional instructions shared by all bots in this room…"
              className="mt-1"
            />
          </div>

          <div>
            <Label htmlFor="drawer-routing-mode">Routing mode</Label>
            <Select
              id="drawer-routing-mode"
              value={routingMode}
              onChange={(e) => setRoutingMode(e.target.value as RoomRoutingMode)}
              className="mt-1"
            >
              <option value="round_robin">Round-robin</option>
              <option value="coordinator">Coordinator</option>
            </Select>
          </div>

          {routingMode === 'coordinator' && (
            <div>
              <Label htmlFor="drawer-coordinator">Coordinator bot</Label>
              <Select
                id="drawer-coordinator"
                value={effectiveCoordinatorId}
                onChange={(e) => setCoordinatorBotId(e.target.value)}
                className="mt-1"
              >
                {resolvedParticipants.map((p) => (
                  <option key={p.bot_id} value={p.bot_id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </div>
          )}

          <div>
            <Label htmlFor="drawer-max-turns">Max bot turns (1–10)</Label>
            <Input
              id="drawer-max-turns"
              type="number"
              min={1}
              max={10}
              value={maxBotTurns}
              onChange={(e) => setMaxBotTurns(Number(e.target.value))}
              className="mt-1"
            />
          </div>

          <FieldError message={settingsError} />

          <Button
            type="submit"
            size="sm"
            variant="primary"
            className="w-full"
            disabled={updateRoomMutation.isPending}
          >
            {updateRoomMutation.isPending ? 'Saving…' : 'Save settings'}
          </Button>
        </form>

        {/* Danger zone */}
        <section className="border-t border-slate-200 pt-4 dark:border-slate-800">
          <Button
            type="button"
            size="sm"
            variant="danger"
            className="w-full"
            onClick={() => setConfirmDeleteOpen(true)}
          >
            <Trash2 className="h-3.5 w-3.5" />
            Delete room
          </Button>
        </section>
      </div>

      <Modal
        open={confirmDeleteOpen}
        onClose={() => setConfirmDeleteOpen(false)}
        title="Delete group room?"
        description={`Permanently delete "${room.title}" and all messages in it? This action cannot be undone.`}
      >
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={() => setConfirmDeleteOpen(false)}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="danger"
            disabled={deleteRoomMutation.isPending}
            onClick={() => deleteRoomMutation.mutate()}
          >
            {deleteRoomMutation.isPending ? 'Deleting…' : 'Delete room'}
          </Button>
        </div>
      </Modal>
    </aside>
  )
}
