import { useState } from 'react'
import {
  Ban,
  Bot as BotIcon,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Crown,
  GitBranch,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  Users,
  X,
  XCircle,
} from 'lucide-react'
import type { ToolCallItem, ToolCallStatus } from '../../types/api'
import { approvalsApi } from '../../api/endpoints'
import { ApiError } from '../../api/client'
import { formatDateTime, formatDuration, safeJsonStringify } from '../../lib/format'
import {
  getManagementToolMeta,
  summarizeManagementAction,
  type BotAccent,
} from '../../lib/rooms'
import { Badge, type BadgeTone } from '../ui/Badge'
import { Button } from '../ui/Button'

const statusMeta: Record<ToolCallStatus, { label: string; tone: BadgeTone; icon: typeof ShieldCheck }> = {
  running: { label: 'Running', tone: 'sky', icon: Loader2 },
  done: { label: 'Done', tone: 'emerald', icon: CheckCircle2 },
  error: { label: 'Error', tone: 'rose', icon: XCircle },
  awaiting_approval: { label: 'Approval required', tone: 'amber', icon: ShieldAlert },
  pending: { label: 'Pending', tone: 'amber', icon: Clock },
  approved: { label: 'Approved', tone: 'emerald', icon: CheckCircle2 },
  denied: { label: 'Denied', tone: 'slate', icon: Ban },
  expired: { label: 'Expired', tone: 'rose', icon: Clock },
}

export interface ManagementActionCardProps {
  toolCall: ToolCallItem
  botName?: string | null
  botAccent?: BotAccent
  defaultExpanded?: boolean
  onApprovalDecision?: (
    toolCallId: string,
    approvalId: string,
    decision: 'approved' | 'denied' | 'expired',
  ) => void
}

function isPendingStatus(status: ToolCallStatus): boolean {
  return status === 'awaiting_approval' || status === 'pending'
}

function ManagementActionIcon({
  toolName,
  category,
  className,
}: {
  toolName: string
  category?: 'bot' | 'group' | 'workflow'
  className?: string
}) {
  if (toolName === 'set_group_leader') return <Crown className={className} />
  if (category === 'bot') return <BotIcon className={className} />
  if (category === 'group') return <Users className={className} />
  if (category === 'workflow') return <GitBranch className={className} />
  return <ShieldCheck className={className} />
}

export function ManagementActionCard({
  toolCall,
  botName,
  botAccent,
  defaultExpanded = false,
  onApprovalDecision,
}: ManagementActionCardProps) {
  const [decided, setDecided] = useState<{
    approvalId: string
    status: 'approved' | 'denied' | 'expired'
  } | null>(null)
  const [submitting, setSubmitting] = useState<'approve' | 'deny' | null>(null)
  const [approvalError, setApprovalError] = useState<string | null>(null)
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)

  const localStatus: ToolCallStatus =
    isPendingStatus(toolCall.status) &&
    toolCall.approval_id &&
    decided?.approvalId === toolCall.approval_id
      ? decided.status
      : toolCall.status

  const expanded = userExpanded ?? (defaultExpanded || isPendingStatus(localStatus))

  const actionMeta = getManagementToolMeta(toolCall.name)
  const sMeta = statusMeta[localStatus] ?? statusMeta.running
  const StatusIcon = sMeta.icon
  const duration = formatDuration(toolCall.duration_ms, toolCall.started_at, toolCall.finished_at)
  const summary = summarizeManagementAction(toolCall.name, toolCall.arguments, toolCall.output)
  const argsText = safeJsonStringify(toolCall.arguments)
  const outputText =
    toolCall.output === undefined || toolCall.output === null
      ? ''
      : safeJsonStringify(toolCall.output)

  const canDecide = isPendingStatus(localStatus) && Boolean(toolCall.approval_id)

  const handleApproval = async (decision: 'approve' | 'deny') => {
    if (!toolCall.approval_id || submitting) return
    setUserExpanded(true)
    setSubmitting(decision)
    setApprovalError(null)
    try {
      const res =
        decision === 'approve'
          ? await approvalsApi.approve(toolCall.approval_id)
          : await approvalsApi.deny(toolCall.approval_id)
      const resolvedStatus: 'approved' | 'denied' | 'expired' =
        res?.status === 'expired'
          ? 'expired'
          : decision === 'approve'
            ? 'approved'
            : 'denied'
      setDecided({ approvalId: toolCall.approval_id, status: resolvedStatus })
      onApprovalDecision?.(toolCall.id, toolCall.approval_id, resolvedStatus)
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Failed to submit approval decision.'
      const lower = message.toLowerCase()
      const isConflictOrGone =
        err instanceof ApiError && (err.status === 409 || err.status === 410)
      if (lower.includes('expired')) {
        setDecided({ approvalId: toolCall.approval_id, status: 'expired' })
        setApprovalError('This approval request has expired.')
        onApprovalDecision?.(toolCall.id, toolCall.approval_id, 'expired')
      } else if (isConflictOrGone || lower.includes('already')) {
        setApprovalError(message || 'This approval request was already decided.')
      } else {
        setApprovalError(message)
      }
    } finally {
      setSubmitting(null)
    }
  }

  return (
    <div
      data-testid={`management-action-card-${toolCall.id}`}
      data-tool-name={toolCall.name}
      className={`my-2 overflow-hidden rounded-xl border text-xs ${
        isPendingStatus(localStatus)
          ? 'border-amber-300 bg-amber-50/70 dark:border-amber-700/80 dark:bg-amber-950/35'
          : actionMeta?.isDestructive
            ? 'border-rose-200 bg-rose-50/50 dark:border-rose-900/60 dark:bg-rose-950/25'
            : 'border-indigo-200 bg-indigo-50/50 dark:border-indigo-900/70 dark:bg-indigo-950/30'
      }`}
    >
      <button
        type="button"
        onClick={() => setUserExpanded(!expanded)}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-indigo-100/50 dark:hover:bg-indigo-900/30"
      >
        <div className="flex min-w-0 items-center gap-2">
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
          )}
          <ManagementActionIcon
            toolName={toolCall.name}
            category={actionMeta?.category}
            className="h-3.5 w-3.5 shrink-0 text-indigo-600 dark:text-indigo-400"
          />
          {botName && (
            <span
              className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold ring-1 ${
                botAccent?.badge ??
                'bg-indigo-50 text-indigo-700 ring-indigo-200 dark:bg-indigo-950/70 dark:text-indigo-300 dark:ring-indigo-800'
              }`}
            >
              {botName}
            </span>
          )}
          <span className="truncate font-semibold text-slate-900 dark:text-slate-100">
            {actionMeta?.label ?? toolCall.name}
          </span>
          <Badge tone="indigo" className="hidden px-1.5 py-0 text-[10px] sm:inline-flex">
            Management
          </Badge>
          {summary && (
            <span className="truncate text-[11px] text-slate-600 dark:text-slate-300">
              · {summary}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {duration && <span className="text-[10px] text-slate-500">{duration}</span>}
          <Badge tone={sMeta.tone}>
            <StatusIcon
              className={`h-3 w-3 ${localStatus === 'running' ? 'animate-spin' : ''}`}
            />
            {sMeta.label}
          </Badge>
        </div>
      </button>

      {expanded && (
        <div className="space-y-2.5 border-t border-indigo-200/80 px-3 py-2.5 dark:border-indigo-900/60">
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600 dark:text-slate-300">
            <span className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
              {toolCall.name}
            </span>
            {summary && <span>· {summary}</span>}
          </div>

          {canDecide && (
            <div className="rounded-lg border border-amber-300 bg-white/90 p-2.5 dark:border-amber-800 dark:bg-slate-900/80">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-medium text-amber-900 dark:text-amber-200">
                  Approve this management action?
                </div>
                {toolCall.expires_at && (
                  <div className="text-[10px] text-amber-700 dark:text-amber-400">
                    Expires {formatDateTime(toolCall.expires_at)}
                  </div>
                )}
              </div>
              <div className="mt-2 flex flex-wrap gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="primary"
                  disabled={submitting !== null}
                  onClick={() => void handleApproval('approve')}
                >
                  <Check className="h-3.5 w-3.5" />
                  {submitting === 'approve' ? 'Approving…' : 'Approve'}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="danger"
                  disabled={submitting !== null}
                  onClick={() => void handleApproval('deny')}
                >
                  <X className="h-3.5 w-3.5" />
                  {submitting === 'deny' ? 'Denying…' : 'Deny'}
                </Button>
              </div>
            </div>
          )}

          {approvalError && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
            >
              {approvalError}
            </div>
          )}

          {argsText && argsText !== 'null' && argsText !== '{}' && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                Parameters
              </div>
              <pre className="max-h-48 overflow-auto rounded-lg bg-slate-900 p-2.5 font-mono text-[11px] text-slate-100">
                {argsText}
              </pre>
            </div>
          )}

          {outputText && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                Result
              </div>
              <pre className="max-h-48 overflow-auto rounded-lg bg-slate-900 p-2.5 font-mono text-[11px] text-slate-100">
                {outputText}
              </pre>
            </div>
          )}

          {toolCall.error && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
            >
              {toolCall.error}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
