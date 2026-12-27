import type { FormEvent } from 'react'
import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Crown, GitBranch, Pencil, Plus, Trash2, UserMinus, Users, X } from 'lucide-react'
import { roomsApi, workflowsApi } from '../../api/endpoints'
import type { Bot, Room, Workflow } from '../../types/api'
import { getBotAccent, getRoomLeaderBotId, resolveParticipant } from '../../lib/rooms'
import { useUiStore } from '../../stores/uiStore'
import { BotAvatar } from '../common/BotAvatar'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { FieldError, Input, Label, Select, Textarea } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { WorkflowModal } from './WorkflowModal'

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

  const currentLeaderId = getRoomLeaderBotId(room) ?? ''

  const [title, setTitle] = useState(room.title)
  const [instructions, setInstructions] = useState(room.room_instructions ?? '')
  const [leaderBotId, setLeaderBotId] = useState(currentLeaderId)
  const [workflowMaxTurns, setWorkflowMaxTurns] = useState(room.workflow_max_turns ?? 20)
  const [botToAdd, setBotToAdd] = useState('')
  const [settingsError, setSettingsError] = useState<string | null>(null)
  const [participantError, setParticipantError] = useState<string | null>(null)
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
  const [workflowModalOpen, setWorkflowModalOpen] = useState(false)
  const [editingWorkflow, setEditingWorkflow] = useState<Workflow | null>(null)
  const [deleteWorkflowTarget, setDeleteWorkflowTarget] = useState<Workflow | null>(null)

  const { data: workflowsData, isLoading: loadingWorkflows } = useQuery({
    queryKey: ['room-workflows', room.id],
    queryFn: () => workflowsApi.listByRoom(room.id),
  })
  const workflows = Array.isArray(workflowsData) ? workflowsData : []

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

  const effectiveLeaderId = useMemo(() => {
    if (leaderBotId && room.participants.some((p) => p.bot_id === leaderBotId)) {
      return leaderBotId
    }
    return resolvedParticipants[0]?.bot_id ?? ''
  }, [leaderBotId, resolvedParticipants, room.participants])

  const updateRoomMutation = useMutation({
    mutationFn: () => {
      const clampedBudget = Math.min(50, Math.max(1, Math.round(Number(workflowMaxTurns) || 20)))
      return roomsApi.update(room.id, {
        title: title.trim(),
        room_instructions: instructions.trim() || null,
        routing_mode: 'leader',
        leader_bot_id: effectiveLeaderId || null,
        workflow_max_turns: clampedBudget,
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
      if (currentLeaderId === removedBotId) {
        const nextLeader = getRoomLeaderBotId(updated) ?? ''
        setLeaderBotId(nextLeader)
      }
      pushToast('Bot removed from room.', 'success')
    },
    onError: (err: unknown) => {
      setParticipantError(err instanceof Error ? err.message : 'Failed to remove bot.')
    },
  })

  const deleteRoomMutation = useMutation({
    mutationFn: () => roomsApi.delete(room.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      queryClient.removeQueries({ queryKey: ['room', room.id] })
      queryClient.removeQueries({ queryKey: ['room-messages', room.id] })
      queryClient.removeQueries({ queryKey: ['room-workflows', room.id] })
      pushToast('Room deleted.', 'success')
      setConfirmDeleteOpen(false)
      onDeleted()
    },
    onError: (err: unknown) => {
      setSettingsError(err instanceof Error ? err.message : 'Failed to delete room.')
      setConfirmDeleteOpen(false)
    },
  })

  const deleteWorkflowMutation = useMutation({
    mutationFn: (workflowId: string) => workflowsApi.delete(workflowId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['room-workflows', room.id] })
      void queryClient.invalidateQueries({ queryKey: ['room', room.id] })
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      pushToast('Workflow deleted.', 'success')
      setDeleteWorkflowTarget(null)
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to delete workflow.', 'error')
      setDeleteWorkflowTarget(null)
    },
  })

  const handleSaveSettings = (e: FormEvent) => {
    e.preventDefault()
    setSettingsError(null)
    if (!title.trim()) {
      setSettingsError('Room title is required.')
      return
    }
    if (
      !Number.isFinite(Number(workflowMaxTurns)) ||
      Number(workflowMaxTurns) < 1 ||
      Number(workflowMaxTurns) > 50
    ) {
      setSettingsError('Workflow step budget must be between 1 and 50.')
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
              const isLeader = currentLeaderId === p.bot_id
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
                        {isLeader && (
                          <Badge tone="amber" className="px-1.5 py-0 text-[9px]">
                            <Crown className="h-2.5 w-2.5" />
                            Leader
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

        {/* Workflows */}
        <section
          aria-label="Room workflows"
          className="space-y-2.5 border-t border-slate-200 pt-4 dark:border-slate-800"
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              <GitBranch className="h-3.5 w-3.5 text-indigo-500" />
              Workflows ({workflows.length})
            </h3>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              onClick={() => {
                setEditingWorkflow(null)
                setWorkflowModalOpen(true)
              }}
            >
              <Plus className="h-3 w-3" />
              New
            </Button>
          </div>

          {loadingWorkflows ? (
            <p className="text-xs text-slate-500 dark:text-slate-400">Loading workflows…</p>
          ) : workflows.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-200 px-3 py-2.5 text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
              No workflows yet. Create one to define ordered sequential or parallel steps for this
              team.
            </p>
          ) : (
            <ul className="space-y-2">
              {workflows.map((wf) => (
                <li
                  key={wf.id}
                  data-testid={`workflow-item-${wf.id}`}
                  className="rounded-xl border border-slate-200 bg-white p-2.5 dark:border-slate-700 dark:bg-slate-950"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="truncate text-xs font-semibold text-slate-900 dark:text-slate-100">
                          {wf.name}
                        </span>
                        {wf.is_default && (
                          <Badge tone="emerald" className="px-1.5 py-0 text-[9px]">
                            Default
                          </Badge>
                        )}
                      </div>
                      {wf.description && (
                        <p className="mt-0.5 line-clamp-2 text-[11px] text-slate-500 dark:text-slate-400">
                          {wf.description}
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        onClick={() => {
                          setEditingWorkflow(wf)
                          setWorkflowModalOpen(true)
                        }}
                        aria-label={`Edit workflow ${wf.name}`}
                        className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleteWorkflowTarget(wf)}
                        aria-label={`Delete workflow ${wf.name}`}
                        className="rounded-lg p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-950 dark:hover:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {wf.steps.length > 0 && (
                    <ol className="mt-2 space-y-1 border-t border-slate-100 pt-2 dark:border-slate-800">
                      {wf.steps.map((step, sIdx) => {
                        const botNames = step.bot_ids
                          .map((id) => botMap.get(id)?.name ?? resolvedParticipants.find((p) => p.bot_id === id)?.name ?? 'Unknown')
                          .join(', ')
                        return (
                          <li
                            key={step.id || sIdx}
                            className="flex flex-wrap items-center gap-1 text-[10px] text-slate-600 dark:text-slate-300"
                          >
                            <span className="font-semibold text-slate-500 dark:text-slate-400">
                              {sIdx + 1}.
                            </span>
                            <span className="font-medium">{step.title}</span>
                            <Badge
                              tone={step.mode === 'parallel' ? 'sky' : 'slate'}
                              className="px-1.5 py-0 text-[9px]"
                            >
                              {step.mode}
                            </Badge>
                            {botNames && (
                              <span className="truncate text-slate-500 dark:text-slate-400">
                                ({botNames})
                              </span>
                            )}
                          </li>
                        )
                      })}
                    </ol>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Settings form */}
        <form
          onSubmit={handleSaveSettings}
          className="space-y-3 border-t border-slate-200 pt-4 dark:border-slate-800"
        >
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Team Settings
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
            <Label htmlFor="drawer-leader">Team leader</Label>
            <Select
              id="drawer-leader"
              value={effectiveLeaderId}
              onChange={(e) => setLeaderBotId(e.target.value)}
              className="mt-1"
            >
              {resolvedParticipants.map((p) => (
                <option key={p.bot_id} value={p.bot_id}>
                  {p.name}
                </option>
              ))}
            </Select>
          </div>

          <div>
            <Label htmlFor="drawer-workflow-max-turns">Workflow step budget (1–50)</Label>
            <Input
              id="drawer-workflow-max-turns"
              type="number"
              min={1}
              max={50}
              value={workflowMaxTurns}
              onChange={(e) => setWorkflowMaxTurns(Number(e.target.value))}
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

      <WorkflowModal
        open={workflowModalOpen}
        roomId={room.id}
        participants={resolvedParticipants}
        editingWorkflow={editingWorkflow}
        onClose={() => {
          setWorkflowModalOpen(false)
          setEditingWorkflow(null)
        }}
      />

      <Modal
        open={Boolean(deleteWorkflowTarget)}
        onClose={() => setDeleteWorkflowTarget(null)}
        title="Delete workflow?"
        description={
          deleteWorkflowTarget
            ? `Permanently delete workflow "${deleteWorkflowTarget.name}"? Existing messages are kept.`
            : ''
        }
      >
        <div className="flex justify-end gap-2">
          <Button
            type="button"
            variant="secondary"
            onClick={() => setDeleteWorkflowTarget(null)}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="danger"
            disabled={deleteWorkflowMutation.isPending}
            onClick={() => {
              if (deleteWorkflowTarget) {
                deleteWorkflowMutation.mutate(deleteWorkflowTarget.id)
              }
            }}
          >
            {deleteWorkflowMutation.isPending ? 'Deleting…' : 'Delete workflow'}
          </Button>
        </div>
      </Modal>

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
