import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  CalendarClock,
  ChevronDown,
  ChevronRight,
  Clock,
  ExternalLink,
  History,
  Loader2,
  Pause,
  Pencil,
  Play,
  Plus,
  Trash2,
  Zap,
} from 'lucide-react'
import { botsApi, conversationsApi, routinesApi } from '../../api/endpoints'
import type {
  Routine,
  RoutineCreateInput,
  RoutineDeliveryMode,
  RoutineScheduleType,
} from '../../types/api'
import { useAuthStore } from '../../stores/authStore'
import { useUiStore } from '../../stores/uiStore'
import { formatDateTime, formatDuration } from '../../lib/format'
import { AppShell } from '../../components/layout/AppShell'
import { Badge, type BadgeTone } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { FieldError, Input, Label, Select, Textarea } from '../../components/ui/Input'
import { Modal } from '../../components/ui/Modal'
import { Spinner } from '../../components/ui/Spinner'

const scheduleHints: Record<RoutineScheduleType, { label: string; placeholder: string; hint: string }> = {
  cron: {
    label: 'Cron expression (5 fields)',
    placeholder: '0 9 * * 1-5',
    hint: 'Format: minute hour day month weekday. Example: "0 9 * * 1-5" runs weekdays at 09:00.',
  },
  interval: {
    label: 'Interval',
    placeholder: '3600',
    hint: 'Seconds between runs (e.g. "3600" for hourly, "86400" for daily).',
  },
  once: {
    label: 'Run at (ISO timestamp)',
    placeholder: '2026-12-31T14:00:00Z',
    hint: 'ISO 8601 date/time for a one-off run.',
  },
}

function statusTone(status: string | null | undefined): BadgeTone {
  switch (status) {
    case 'success':
      return 'emerald'
    case 'failed':
      return 'rose'
    case 'running':
      return 'sky'
    case 'skipped':
      return 'amber'
    default:
      return 'slate'
  }
}

interface RoutineFormState {
  name: string
  bot_id: string
  prompt: string
  schedule_type: RoutineScheduleType
  schedule_expr: string
  timezone: string
  delivery_mode: RoutineDeliveryMode
  conversation_id: string
}

function getDefaultTimezone(userTz?: string): string {
  if (userTz) return userTz
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

function RunHistoryDrawer({ routineId }: { routineId: string }) {
  const { data: runs = [], isLoading, error } = useQuery({
    queryKey: ['routine-runs', routineId],
    queryFn: () => routinesApi.listRuns(routineId),
  })

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 py-3 text-xs text-slate-500">
        <Spinner className="h-4 w-4" label="Loading run history…" />
        Loading run history…
      </div>
    )
  }

  if (error) {
    return (
      <p role="alert" className="py-2 text-xs text-rose-600 dark:text-rose-400">
        {error instanceof Error ? error.message : 'Failed to load run history.'}
      </p>
    )
  }

  if (runs.length === 0) {
    return (
      <p className="py-2 text-xs text-slate-500 dark:text-slate-400">
        No runs recorded yet.
      </p>
    )
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[540px] border-collapse text-left text-xs">
        <thead>
          <tr className="border-b border-slate-200 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:text-slate-400">
            <th className="py-2 pr-3">Status</th>
            <th className="py-2 pr-3">Started</th>
            <th className="py-2 pr-3">Duration</th>
            <th className="py-2 pr-3">Summary / Error</th>
            <th className="py-2 text-right">Chat</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
          {runs.map((run) => (
            <tr key={run.id}>
              <td className="py-2 pr-3">
                <Badge tone={statusTone(run.status)}>{run.status}</Badge>
              </td>
              <td className="py-2 pr-3 text-slate-600 dark:text-slate-300">
                {formatDateTime(run.started_at)}
              </td>
              <td className="py-2 pr-3 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                {formatDuration(run.duration_ms, run.started_at, run.finished_at) ?? '—'}
              </td>
              <td className="max-w-xs py-2 pr-3">
                {run.error_message ? (
                  <span className="text-rose-600 dark:text-rose-400">{run.error_message}</span>
                ) : (
                  <span className="text-slate-700 dark:text-slate-300">
                    {run.output_summary || '—'}
                  </span>
                )}
              </td>
              <td className="py-2 text-right">
                {run.conversation_id ? (
                  <Link
                    to={`/c/${run.conversation_id}`}
                    className="inline-flex items-center gap-1 font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                  >
                    Open
                    <ExternalLink className="h-3 w-3" />
                  </Link>
                ) : (
                  <span className="text-slate-400">—</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function RoutinesPage() {
  const user = useAuthStore((s) => s.user)
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const [formOpen, setFormOpen] = useState(false)
  const [editingRoutine, setEditingRoutine] = useState<Routine | null>(null)
  const [form, setForm] = useState<RoutineFormState>({
    name: '',
    bot_id: '',
    prompt: '',
    schedule_type: 'cron',
    schedule_expr: '0 9 * * *',
    timezone: getDefaultTimezone(user?.timezone),
    delivery_mode: 'dedicated',
    conversation_id: '',
  })
  const [formError, setFormError] = useState<string | null>(null)
  const [expandedHistoryIds, setExpandedHistoryIds] = useState<Record<string, boolean>>({})
  const [runningId, setRunningId] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Routine | null>(null)

  const { data: routines = [], isLoading, error } = useQuery({
    queryKey: ['routines'],
    queryFn: routinesApi.list,
  })

  const { data: bots = [] } = useQuery({
    queryKey: ['bots'],
    queryFn: botsApi.list,
  })

  const { data: conversations = [] } = useQuery({
    queryKey: ['conversations'],
    queryFn: () => conversationsApi.list(),
    enabled: formOpen && form.delivery_mode === 'existing',
  })

  const botMap = new Map(bots.map((b) => [b.id, b]))

  const openCreate = () => {
    setEditingRoutine(null)
    setForm({
      name: '',
      bot_id: bots[0]?.id ?? '',
      prompt: '',
      schedule_type: 'cron',
      schedule_expr: '0 9 * * *',
      timezone: getDefaultTimezone(user?.timezone),
      delivery_mode: 'dedicated',
      conversation_id: '',
    })
    setFormError(null)
    setFormOpen(true)
  }

  const openEdit = (routine: Routine) => {
    setEditingRoutine(routine)
    setForm({
      name: routine.name,
      bot_id: routine.bot_id,
      prompt: routine.prompt,
      schedule_type: routine.schedule_type,
      schedule_expr: routine.schedule_expr,
      timezone: routine.timezone || getDefaultTimezone(user?.timezone),
      delivery_mode: routine.delivery_mode,
      conversation_id: routine.conversation_id ?? '',
    })
    setFormError(null)
    setFormOpen(true)
  }

  const saveMutation = useMutation({
    mutationFn: (payload: RoutineCreateInput) =>
      editingRoutine
        ? routinesApi.update(editingRoutine.id, payload)
        : routinesApi.create(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['routines'] })
      setFormOpen(false)
      pushToast(editingRoutine ? 'Routine updated.' : 'Routine created.', 'success')
    },
    onError: (err: unknown) => {
      setFormError(err instanceof Error ? err.message : 'Failed to save routine.')
    },
  })

  const togglePauseMutation = useMutation({
    mutationFn: (routine: Routine) =>
      routine.is_paused ? routinesApi.resume(routine.id) : routinesApi.pause(routine.id),
    onSuccess: (updated, routine) => {
      void queryClient.invalidateQueries({ queryKey: ['routines'] })
      pushToast(
        updated?.is_paused ?? !routine.is_paused ? 'Routine paused.' : 'Routine resumed.',
        'success',
      )
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to update routine.', 'error')
    },
  })

  const runNowMutation = useMutation({
    mutationFn: async (routineId: string) => {
      setRunningId(routineId)
      return routinesApi.runNow(routineId)
    },
    onSuccess: (_run, routineId) => {
      void queryClient.invalidateQueries({ queryKey: ['routines'] })
      void queryClient.invalidateQueries({ queryKey: ['routine-runs', routineId] })
      setExpandedHistoryIds((prev) => ({ ...prev, [routineId]: true }))
      pushToast('Routine triggered.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to run routine.', 'error')
    },
    onSettled: () => setRunningId(null),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => routinesApi.delete(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['routines'] })
      setDeleteTarget(null)
      pushToast('Routine deleted.', 'success')
    },
    onError: (err: unknown) => {
      pushToast(err instanceof Error ? err.message : 'Failed to delete routine.', 'error')
    },
  })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    if (!form.name.trim()) {
      setFormError('Routine name is required.')
      return
    }
    if (!form.bot_id) {
      setFormError('Please select a target bot.')
      return
    }
    if (!form.prompt.trim()) {
      setFormError('Prompt is required.')
      return
    }
    if (!form.schedule_expr.trim()) {
      setFormError('Schedule expression is required.')
      return
    }
    saveMutation.mutate({
      name: form.name.trim(),
      bot_id: form.bot_id,
      prompt: form.prompt.trim(),
      schedule_type: form.schedule_type,
      schedule_expr: form.schedule_expr.trim(),
      timezone: form.timezone.trim() || 'UTC',
      delivery_mode: form.delivery_mode,
      conversation_id:
        form.delivery_mode === 'existing' && form.conversation_id ? form.conversation_id : null,
    })
  }

  const toggleHistory = (id: string) => {
    setExpandedHistoryIds((prev) => ({ ...prev, [id]: !prev[id] }))
  }

  const hintMeta = scheduleHints[form.schedule_type]

  return (
    <AppShell
      title="Routines"
      headerActions={
        <Button size="sm" variant="primary" onClick={openCreate}>
          <Plus className="h-3.5 w-3.5" />
          New Routine
        </Button>
      }
    >
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-5xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
                Scheduled Routines
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Run bot prompts automatically on cron, interval, or one-off schedules.
              </p>
            </div>
            <Badge tone="slate">
              {routines.length} {routines.length === 1 ? 'routine' : 'routines'}
            </Badge>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
            >
              {error instanceof Error ? error.message : 'Failed to load routines.'}
            </div>
          )}

          {isLoading ? (
            <div className="flex justify-center py-12">
              <Spinner label="Loading routines…" className="h-6 w-6" />
            </div>
          ) : routines.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center dark:border-slate-700">
              <CalendarClock className="mx-auto h-8 w-8 text-slate-400" />
              <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">
                No routines yet
              </p>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Create a routine to automate daily summaries, reminders, or checks.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {routines.map((routine) => {
                const bot = botMap.get(routine.bot_id)
                const historyOpen = Boolean(expandedHistoryIds[routine.id])
                return (
                  <article
                    key={routine.id}
                    data-testid={`routine-card-${routine.id}`}
                    className="overflow-hidden rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
                  >
                    <div className="space-y-3 p-4">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                              {routine.name}
                            </h2>
                            <Badge tone={routine.is_paused ? 'amber' : 'emerald'}>
                              {routine.is_paused ? 'Paused' : 'Active'}
                            </Badge>
                            {routine.last_status && (
                              <Badge tone={statusTone(routine.last_status)}>
                                Last: {routine.last_status}
                              </Badge>
                            )}
                          </div>
                          <p className="line-clamp-2 text-xs text-slate-600 dark:text-slate-300">
                            {routine.prompt}
                          </p>
                        </div>

                        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={togglePauseMutation.isPending}
                            onClick={() => togglePauseMutation.mutate(routine)}
                          >
                            {routine.is_paused ? (
                              <>
                                <Play className="h-3 w-3" />
                                Resume
                              </>
                            ) : (
                              <>
                                <Pause className="h-3 w-3" />
                                Pause
                              </>
                            )}
                          </Button>
                          <Button
                            size="sm"
                            variant="primary"
                            disabled={runningId === routine.id}
                            onClick={() => runNowMutation.mutate(routine.id)}
                          >
                            {runningId === routine.id ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <Zap className="h-3 w-3" />
                            )}
                            Run Now
                          </Button>
                          <button
                            type="button"
                            onClick={() => openEdit(routine)}
                            aria-label={`Edit ${routine.name}`}
                            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(routine)}
                            aria-label={`Delete ${routine.name}`}
                            className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-100 hover:text-rose-600 dark:text-slate-400 dark:hover:bg-rose-950 dark:hover:text-rose-400"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                        <span>
                          Bot:{' '}
                          <strong className="font-medium text-slate-700 dark:text-slate-200">
                            {bot?.name ?? routine.bot_id}
                          </strong>
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-3 w-3" />
                          <span className="font-mono text-slate-700 dark:text-slate-200">
                            {routine.schedule_type}: {routine.schedule_expr}
                          </span>{' '}
                          ({routine.timezone})
                        </span>
                        <span>
                          Delivery:{' '}
                          <strong className="font-medium text-slate-700 dark:text-slate-200">
                            {routine.delivery_mode === 'existing' ? 'Existing chat' : 'Dedicated chat'}
                          </strong>
                          {routine.delivery_mode === 'existing' && routine.conversation_id && (
                            <Link
                              to={`/c/${routine.conversation_id}`}
                              className="ml-1 text-indigo-600 hover:underline dark:text-indigo-400"
                            >
                              Open
                            </Link>
                          )}
                        </span>
                        <span>Next: {formatDateTime(routine.next_run_at)}</span>
                        <span>Last: {formatDateTime(routine.last_run_at)}</span>
                      </div>

                      <div className="pt-1">
                        <button
                          type="button"
                          onClick={() => toggleHistory(routine.id)}
                          aria-expanded={historyOpen}
                          className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-700 dark:text-indigo-400 dark:hover:text-indigo-300"
                        >
                          {historyOpen ? (
                            <ChevronDown className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" />
                          )}
                          <History className="h-3.5 w-3.5" />
                          Run History
                        </button>
                      </div>
                    </div>

                    {historyOpen && (
                      <div className="border-t border-slate-200 bg-slate-50/70 px-4 py-3 dark:border-slate-800 dark:bg-slate-950/50">
                        <RunHistoryDrawer routineId={routine.id} />
                      </div>
                    )}
                  </article>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Create / Edit Routine Modal */}
      <Modal
        open={formOpen}
        title={editingRoutine ? 'Edit Routine' : 'New Routine'}
        description="Configure when and how this bot executes your prompt."
        onClose={() => setFormOpen(false)}
        maxWidthClass="max-w-xl"
      >
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="routine-name">Name</Label>
              <Input
                id="routine-name"
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                placeholder="Morning Briefing"
                className="mt-1"
              />
            </div>
            <div>
              <Label htmlFor="routine-bot">Target Bot</Label>
              <Select
                id="routine-bot"
                value={form.bot_id}
                onChange={(e) => setForm((f) => ({ ...f, bot_id: e.target.value }))}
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
          </div>

          <div>
            <Label htmlFor="routine-prompt">Prompt</Label>
            <Textarea
              id="routine-prompt"
              rows={3}
              value={form.prompt}
              onChange={(e) => setForm((f) => ({ ...f, prompt: e.target.value }))}
              placeholder="Summarize my key updates and top priorities for today."
              className="mt-1"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <Label htmlFor="routine-schedule-type">Schedule Type</Label>
              <Select
                id="routine-schedule-type"
                value={form.schedule_type}
                onChange={(e) => {
                  const nextType = e.target.value as RoutineScheduleType
                  setForm((f) => ({
                    ...f,
                    schedule_type: nextType,
                    schedule_expr:
                      editingRoutine?.schedule_type === nextType
                        ? editingRoutine.schedule_expr
                        : scheduleHints[nextType].placeholder,
                  }))
                }}
                className="mt-1"
              >
                <option value="cron">Cron</option>
                <option value="interval">Interval</option>
                <option value="once">Once</option>
              </Select>
            </div>
            <div className="sm:col-span-2">
              <Label htmlFor="routine-schedule-expr">{hintMeta.label}</Label>
              <Input
                id="routine-schedule-expr"
                value={form.schedule_expr}
                onChange={(e) => setForm((f) => ({ ...f, schedule_expr: e.target.value }))}
                placeholder={hintMeta.placeholder}
                className="mt-1 font-mono text-xs"
              />
              <p className="mt-1 text-[10px] text-slate-500 dark:text-slate-400">
                {hintMeta.hint}
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="routine-timezone">Timezone</Label>
              <Input
                id="routine-timezone"
                value={form.timezone}
                onChange={(e) => setForm((f) => ({ ...f, timezone: e.target.value }))}
                placeholder="America/Havana"
                className="mt-1"
              />
            </div>
            <div>
              <Label htmlFor="routine-delivery">Delivery Mode</Label>
              <Select
                id="routine-delivery"
                value={form.delivery_mode}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    delivery_mode: e.target.value as RoutineDeliveryMode,
                  }))
                }
                className="mt-1"
              >
                <option value="dedicated">Dedicated conversation</option>
                <option value="existing">Existing conversation</option>
              </Select>
            </div>
          </div>

          {form.delivery_mode === 'existing' && (
            <div>
              <Label htmlFor="routine-conversation">Existing Conversation</Label>
              <Select
                id="routine-conversation"
                value={form.conversation_id}
                onChange={(e) => setForm((f) => ({ ...f, conversation_id: e.target.value }))}
                className="mt-1"
              >
                <option value="">Select a conversation…</option>
                {conversations.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title}
                  </option>
                ))}
              </Select>
            </div>
          )}

          <FieldError message={formError} />

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setFormOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={saveMutation.isPending}>
              {saveMutation.isPending
                ? 'Saving…'
                : editingRoutine
                  ? 'Save Changes'
                  : 'Create Routine'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Delete Confirmation Modal */}
      <Modal
        open={Boolean(deleteTarget)}
        title="Delete routine?"
        description="This routine and its run history will be removed."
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
