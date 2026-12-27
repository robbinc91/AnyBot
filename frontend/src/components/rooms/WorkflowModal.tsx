import type { FormEvent } from 'react'
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react'
import { workflowsApi } from '../../api/endpoints'
import type { Workflow, WorkflowStep, WorkflowStepMode } from '../../types/api'
import { getBotAccent, type ResolvedParticipant } from '../../lib/rooms'
import { useUiStore } from '../../stores/uiStore'
import { BotAvatar } from '../common/BotAvatar'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { FieldError, Input, Label, Select, Textarea } from '../ui/Input'
import { Modal } from '../ui/Modal'

export interface WorkflowModalProps {
  open: boolean
  roomId: string
  participants: ResolvedParticipant[]
  editingWorkflow?: Workflow | null
  onClose: () => void
  onSaved?: (workflow: Workflow) => void
}

// crypto.randomUUID is unavailable on plain-HTTP LAN origins.
function newStepId(): string {
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const h = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}

function createEmptyStep(defaultBotId?: string): WorkflowStep {
  return {
    id: newStepId(),
    title: '',
    bot_ids: defaultBotId ? [defaultBotId] : [],
    instructions: '',
    mode: 'sequential',
  }
}

function WorkflowModalForm({
  roomId,
  participants,
  editingWorkflow,
  onClose,
  onSaved,
}: Omit<WorkflowModalProps, 'open'>) {
  const queryClient = useQueryClient()
  const pushToast = useUiStore((s) => s.pushToast)

  const [name, setName] = useState(editingWorkflow?.name ?? '')
  const [description, setDescription] = useState(editingWorkflow?.description ?? '')
  const [rules, setRules] = useState(editingWorkflow?.rules ?? '')
  const [isDefault, setIsDefault] = useState(editingWorkflow?.is_default ?? false)
  const [steps, setSteps] = useState<WorkflowStep[]>(() => {
    if (editingWorkflow && editingWorkflow.steps.length > 0) {
      const validIds = new Set(participants.map((p) => p.bot_id))
      return editingWorkflow.steps.map((s) => ({
        ...s,
        bot_ids: s.bot_ids.filter((id) => validIds.has(id)),
      }))
    }
    return [createEmptyStep(participants[0]?.bot_id)]
  })
  const [error, setError] = useState<string | null>(null)

  const saveMutation = useMutation({
    mutationFn: () => {
      const payload = {
        name: name.trim(),
        description: description.trim(),
        rules: rules.trim(),
        is_default: isDefault,
        steps: steps.map((s) => ({
          id: s.id,
          title: s.title.trim(),
          bot_ids: s.bot_ids,
          instructions: s.instructions.trim(),
          mode: s.mode,
        })),
      }
      if (editingWorkflow) {
        return workflowsApi.update(editingWorkflow.id, payload)
      }
      return workflowsApi.create(roomId, payload)
    },
    onSuccess: (wf) => {
      void queryClient.invalidateQueries({ queryKey: ['room-workflows', roomId] })
      void queryClient.invalidateQueries({ queryKey: ['room', roomId] })
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      pushToast(editingWorkflow ? 'Workflow updated.' : 'Workflow created.', 'success')
      onSaved?.(wf)
      onClose()
    },
    onError: (err: unknown) => {
      setError(err instanceof Error ? err.message : 'Failed to save workflow.')
    },
  })

  const updateStep = (index: number, patch: Partial<WorkflowStep>) => {
    setSteps((prev) => prev.map((s, idx) => (idx === index ? { ...s, ...patch } : s)))
    setError(null)
  }

  const toggleStepBot = (index: number, botId: string) => {
    setSteps((prev) =>
      prev.map((s, idx) => {
        if (idx !== index) return s
        const exists = s.bot_ids.includes(botId)
        if (!exists && s.bot_ids.length >= 10) return s
        return {
          ...s,
          bot_ids: exists ? s.bot_ids.filter((id) => id !== botId) : [...s.bot_ids, botId],
        }
      }),
    )
    setError(null)
  }

  const moveStep = (index: number, direction: -1 | 1) => {
    const target = index + direction
    if (target < 0 || target >= steps.length) return
    setSteps((prev) => {
      const next = [...prev]
      const [moved] = next.splice(index, 1)
      next.splice(target, 0, moved)
      return next
    })
  }

  const removeStep = (index: number) => {
    if (steps.length <= 1) return
    setSteps((prev) => prev.filter((_, idx) => idx !== index))
    setError(null)
  }

  const addStep = () => {
    if (steps.length >= 20) return
    setSteps((prev) => [...prev, createEmptyStep(participants[0]?.bot_id)])
    setError(null)
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    if (!name.trim()) {
      setError('Workflow name is required.')
      return
    }
    if (steps.length < 1 || steps.length > 20) {
      setError('A workflow must have between 1 and 20 steps.')
      return
    }
    for (let i = 0; i < steps.length; i++) {
      const step = steps[i]
      if (!step.title.trim()) {
        setError(`Step ${i + 1} needs a title.`)
        return
      }
      if (step.bot_ids.length < 1 || step.bot_ids.length > 10) {
        setError(`Step ${i + 1} must select between 1 and 10 member bots.`)
        return
      }
    }
    saveMutation.mutate()
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div>
        <Label htmlFor="workflow-name">Workflow name</Label>
        <Input
          id="workflow-name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={120}
          placeholder="e.g. Research & Review Pipeline"
          className="mt-1"
          required
        />
      </div>

      <div>
        <Label htmlFor="workflow-description">When to use it</Label>
        <Input
          id="workflow-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="e.g. Use for technical proposals that need parallel research then synthesis"
          className="mt-1"
        />
      </div>

      <div>
        <Label htmlFor="workflow-rules">Working rules (optional)</Label>
        <Textarea
          id="workflow-rules"
          value={rules}
          onChange={(e) => setRules(e.target.value)}
          rows={2}
          placeholder="Shared collaboration guidelines for how the team works through this workflow…"
          className="mt-1"
        />
      </div>

      <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-700 dark:text-slate-200">
        <input
          type="checkbox"
          checked={isDefault}
          onChange={(e) => setIsDefault(e.target.checked)}
          className="rounded accent-indigo-600"
        />
        <span>Set as default workflow for this group</span>
      </label>

      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-300">
            Ordered steps ({steps.length}/20)
          </span>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={steps.length >= 20}
            onClick={addStep}
          >
            <Plus className="h-3.5 w-3.5" />
            Add step
          </Button>
        </div>

        <div className="max-h-[42vh] space-y-3 overflow-y-auto pr-1">
          {steps.map((step, index) => (
            <fieldset
              key={step.id}
              data-testid={`workflow-step-editor-${index}`}
              className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-700 dark:bg-slate-900/60"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Badge tone="indigo">Step {index + 1}</Badge>
                  <Badge tone={step.mode === 'parallel' ? 'sky' : 'slate'}>
                    {step.mode === 'parallel' ? 'Parallel' : 'Sequential'}
                  </Badge>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={index === 0}
                    onClick={() => moveStep(index, -1)}
                    aria-label={`Move step ${index + 1} up`}
                    className="rounded-lg p-1 text-slate-500 hover:bg-slate-200 hover:text-slate-800 disabled:opacity-35 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
                  >
                    <ArrowUp className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    disabled={index === steps.length - 1}
                    onClick={() => moveStep(index, 1)}
                    aria-label={`Move step ${index + 1} down`}
                    className="rounded-lg p-1 text-slate-500 hover:bg-slate-200 hover:text-slate-800 disabled:opacity-35 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
                  >
                    <ArrowDown className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    disabled={steps.length <= 1}
                    onClick={() => removeStep(index)}
                    aria-label={`Remove step ${index + 1}`}
                    className="rounded-lg p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-35 dark:hover:bg-rose-950 dark:hover:text-rose-400"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-[1fr_10rem]">
                <div>
                  <Label htmlFor={`step-title-${index}`}>Step title</Label>
                  <Input
                    id={`step-title-${index}`}
                    maxLength={120}
                    value={step.title}
                    onChange={(e) => updateStep(index, { title: e.target.value })}
                    placeholder="e.g. Research"
                    className="mt-1"
                    required
                  />
                </div>
                <div>
                  <Label htmlFor={`step-mode-${index}`}>Execution mode</Label>
                  <Select
                    id={`step-mode-${index}`}
                    value={step.mode}
                    onChange={(e) =>
                      updateStep(index, { mode: e.target.value as WorkflowStepMode })
                    }
                    className="mt-1"
                  >
                    <option value="sequential">Sequential</option>
                    <option value="parallel">Parallel</option>
                  </Select>
                </div>
              </div>

              <div>
                <div className="mb-1 flex items-center justify-between">
                  <span className="text-[11px] font-medium text-slate-600 dark:text-slate-300">
                    Member bots (select 1–10)
                  </span>
                  <span className="text-[10px] text-slate-500 dark:text-slate-400">
                    {step.bot_ids.length} selected
                  </span>
                </div>
                <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {participants.map((p, pIdx) => {
                    const checked = step.bot_ids.includes(p.bot_id)
                    const accent = getBotAccent(p.bot_id, pIdx)
                    return (
                      <label
                        key={p.bot_id}
                        className={`flex cursor-pointer items-center gap-2 rounded-lg border px-2 py-1.5 text-xs transition-colors ${
                          checked
                            ? 'border-indigo-400 bg-indigo-50/70 text-indigo-950 dark:border-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-100'
                            : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200 dark:hover:bg-slate-800/60'
                        }`}
                      >
                        <input
                          type="checkbox"
                          aria-label={`Step ${index + 1} bot ${p.name}`}
                          checked={checked}
                          onChange={() => toggleStepBot(index, p.bot_id)}
                          className="rounded accent-indigo-600"
                        />
                        <BotAvatar
                          icon={p.avatar_icon}
                          name={p.name}
                          className={`h-5 w-5 rounded-md text-[10px] ${accent.avatar}`}
                          iconClassName="h-3 w-3"
                        />
                        <span className="min-w-0 truncate font-medium">{p.name}</span>
                      </label>
                    )
                  })}
                </div>
              </div>

              <div>
                <Label htmlFor={`step-instructions-${index}`}>Step instructions</Label>
                <Textarea
                  id={`step-instructions-${index}`}
                  value={step.instructions}
                  onChange={(e) => updateStep(index, { instructions: e.target.value })}
                  rows={2}
                  placeholder="What the assigned bot(s) should produce in this step…"
                  className="mt-1"
                />
              </div>
            </fieldset>
          ))}
        </div>
      </div>

      <FieldError message={error} />

      <div className="flex justify-end gap-2 pt-2">
        <Button type="button" variant="secondary" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={saveMutation.isPending}>
          {saveMutation.isPending
            ? 'Saving…'
            : editingWorkflow
              ? 'Save workflow'
              : 'Create workflow'}
        </Button>
      </div>
    </form>
  )
}

export function WorkflowModal({
  open,
  roomId,
  participants,
  editingWorkflow = null,
  onClose,
  onSaved,
}: WorkflowModalProps) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editingWorkflow ? `Edit Workflow: ${editingWorkflow.name}` : 'Create Workflow'}
      description="Define ordered steps and whether each step's bots work sequentially or in parallel."
      maxWidthClass="max-w-2xl"
    >
      {open && (
        <WorkflowModalForm
          key={editingWorkflow?.id ?? 'new-workflow'}
          roomId={roomId}
          participants={participants}
          editingWorkflow={editingWorkflow}
          onClose={onClose}
          onSaved={onSaved}
        />
      )}
    </Modal>
  )
}
