import type { FormEvent } from 'react'
import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle } from 'lucide-react'
import { botsApi, roomsApi } from '../../api/endpoints'
import type { Room, RoomRoutingMode } from '../../types/api'
import { getBotAccent } from '../../lib/rooms'
import { useUiStore } from '../../stores/uiStore'
import { BotAvatar } from '../common/BotAvatar'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { FieldError, Input, Label, Select, Textarea } from '../ui/Input'
import { Modal } from '../ui/Modal'

export interface RoomModalProps {
  open: boolean
  editingRoom?: Room | null
  onClose: () => void
  onSaved?: (room: Room) => void
}

function RoomModalForm({
  editingRoom,
  onClose,
  onSaved,
}: Omit<RoomModalProps, 'open'>) {
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const { data: bots = [], isLoading: loadingBots } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })

  const [title, setTitle] = useState(editingRoom?.title ?? '')
  const [selectedBotIds, setSelectedBotIds] = useState<string[]>(
    editingRoom ? editingRoom.participants.map((p) => p.bot_id) : [],
  )
  const [instructions, setInstructions] = useState(editingRoom?.room_instructions ?? '')
  const [routingMode, setRoutingMode] = useState<RoomRoutingMode>(
    editingRoom?.routing_mode ?? 'round_robin',
  )
  const [coordinatorBotId, setCoordinatorBotId] = useState(
    editingRoom?.coordinator_bot_id ?? '',
  )
  const [maxBotTurns, setMaxBotTurns] = useState(editingRoom?.max_bot_turns ?? 5)
  const [error, setError] = useState<string | null>(null)

  const selectedBots = useMemo(() => {
    const set = new Set(selectedBotIds)
    return bots.filter((b) => set.has(b.id))
  }, [bots, selectedBotIds])

  const effectiveCoordinatorId = useMemo(() => {
    if (routingMode !== 'coordinator') return ''
    if (coordinatorBotId && selectedBotIds.includes(coordinatorBotId)) {
      return coordinatorBotId
    }
    return selectedBotIds[0] ?? ''
  }, [coordinatorBotId, routingMode, selectedBotIds])

  const saveMutation = useMutation({
    mutationFn: () => {
      const clampedTurns = Math.min(10, Math.max(1, Math.round(Number(maxBotTurns) || 5)))
      if (editingRoom) {
        return roomsApi.update(editingRoom.id, {
          title: title.trim(),
          room_instructions: instructions.trim() || null,
          routing_mode: routingMode,
          coordinator_bot_id: routingMode === 'coordinator' ? effectiveCoordinatorId || null : null,
          max_bot_turns: clampedTurns,
        })
      }
      return roomsApi.create({
        title: title.trim(),
        bot_ids: selectedBotIds,
        room_instructions: instructions.trim() || null,
        routing_mode: routingMode,
        coordinator_bot_id: routingMode === 'coordinator' ? effectiveCoordinatorId || null : null,
        max_bot_turns: clampedTurns,
      })
    },
    onSuccess: (room) => {
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      void queryClient.invalidateQueries({ queryKey: ['room', room.id] })
      pushToast(editingRoom ? 'Room updated.' : 'Room created.', 'success')
      onSaved?.(room)
      onClose()
    },
    onError: (err: unknown) => {
      setError(err instanceof Error ? err.message : 'Failed to save room.')
    },
  })

  const toggleBot = (botId: string) => {
    setSelectedBotIds((prev) =>
      prev.includes(botId) ? prev.filter((id) => id !== botId) : [...prev, botId],
    )
    setError(null)
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    if (!title.trim()) {
      setError('Room title is required.')
      return
    }
    if (!editingRoom && selectedBotIds.length < 2) {
      setError('Select at least 2 bots to create a group room.')
      return
    }
    if (!Number.isFinite(Number(maxBotTurns)) || Number(maxBotTurns) < 1 || Number(maxBotTurns) > 10) {
      setError('Max bot turns must be between 1 and 10.')
      return
    }
    if (routingMode === 'coordinator' && !effectiveCoordinatorId) {
      setError('Select a coordinator bot from the room participants.')
      return
    }
    saveMutation.mutate()
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div>
        <Label htmlFor="room-title">Room title</Label>
        <Input
          id="room-title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="e.g. Architecture Review"
          className="mt-1"
          required
        />
      </div>

      {!editingRoom && (
        <fieldset className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
          <div className="mb-2 flex items-center justify-between px-1">
            <legend className="text-xs font-medium text-slate-600 dark:text-slate-300">
              Participating bots (select 2+)
            </legend>
            <Badge tone={selectedBotIds.length >= 2 ? 'emerald' : 'amber'}>
              {selectedBotIds.length} selected
            </Badge>
          </div>

          {loadingBots ? (
            <p className="text-xs text-slate-500">Loading bots…</p>
          ) : bots.length < 2 ? (
            <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>You need at least 2 bots to create a group room. Create another bot first.</span>
            </div>
          ) : (
            <div className="grid max-h-48 grid-cols-1 gap-2 overflow-y-auto sm:grid-cols-2">
              {bots.map((bot, idx) => {
                const checked = selectedBotIds.includes(bot.id)
                const accent = getBotAccent(bot.id, idx)
                return (
                  <label
                    key={bot.id}
                    className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-2.5 py-2 text-xs transition-colors ${
                      checked
                        ? 'border-indigo-400 bg-indigo-50/60 text-indigo-950 dark:border-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-100'
                        : 'border-slate-200 text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800/60'
                    }`}
                  >
                    <input
                      type="checkbox"
                      aria-label={bot.name}
                      checked={checked}
                      onChange={() => toggleBot(bot.id)}
                      className="rounded accent-indigo-600"
                    />
                    <BotAvatar
                      icon={bot.avatar_icon}
                      name={bot.name}
                      className={`h-6 w-6 rounded-lg text-xs ${accent.avatar}`}
                      iconClassName="h-3.5 w-3.5"
                    />
                    <span className="min-w-0 truncate font-medium">{bot.name}</span>
                  </label>
                )
              })}
            </div>
          )}
        </fieldset>
      )}

      <div>
        <Label htmlFor="room-instructions">Room instructions (optional)</Label>
        <Textarea
          id="room-instructions"
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          rows={3}
          placeholder="Shared goal, rules, or collaboration guidelines injected for every participating bot…"
          className="mt-1"
        />
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="room-routing-mode">Default routing mode</Label>
          <Select
            id="room-routing-mode"
            value={routingMode}
            onChange={(e) => setRoutingMode(e.target.value as RoomRoutingMode)}
            className="mt-1"
          >
            <option value="round_robin">Round-robin (all bots in order)</option>
            <option value="coordinator">Coordinator (single lead bot)</option>
          </Select>
          <p className="mt-1 text-[10px] text-slate-500 dark:text-slate-400">
            Explicit @mentions always override default routing.
          </p>
        </div>

        <div>
          <Label htmlFor="room-max-turns">Max bot turns (1–10)</Label>
          <Input
            id="room-max-turns"
            type="number"
            min={1}
            max={10}
            value={maxBotTurns}
            onChange={(e) => setMaxBotTurns(Number(e.target.value))}
            className="mt-1"
          />
          <p className="mt-1 text-[10px] text-slate-500 dark:text-slate-400">
            Loop guard per user message (default 5, hard ceiling 10).
          </p>
        </div>
      </div>

      {routingMode === 'coordinator' && (
        <div>
          <Label htmlFor="room-coordinator">Coordinator bot</Label>
          <Select
            id="room-coordinator"
            value={effectiveCoordinatorId}
            onChange={(e) => setCoordinatorBotId(e.target.value)}
            disabled={selectedBots.length === 0}
            className="mt-1"
          >
            {selectedBots.length === 0 ? (
              <option value="">Select participants first</option>
            ) : (
              selectedBots.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))
            )}
          </Select>
        </div>
      )}

      <FieldError message={error} />

      <div className="flex justify-end gap-2 pt-2">
        <Button type="button" variant="secondary" onClick={onClose}>
          Cancel
        </Button>
        <Button
          type="submit"
          variant="primary"
          disabled={saveMutation.isPending || (!editingRoom && bots.length < 2)}
        >
          {saveMutation.isPending
            ? 'Saving…'
            : editingRoom
              ? 'Save room'
              : 'Create room'}
        </Button>
      </div>
    </form>
  )
}

export function RoomModal({ open, editingRoom = null, onClose, onSaved }: RoomModalProps) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editingRoom ? 'Edit Group Room' : 'Create Group Room'}
      description={
        editingRoom
          ? 'Update room instructions, routing mode, or max bot turns. Message history is preserved.'
          : 'Bring 2 or more of your bots into a shared conversation with @mentions and turn routing.'
      }
      maxWidthClass="max-w-xl"
    >
      {open && (
        <RoomModalForm
          key={editingRoom?.id ?? 'new-room'}
          editingRoom={editingRoom}
          onClose={onClose}
          onSaved={onSaved}
        />
      )}
    </Modal>
  )
}
