import { useState } from 'react'
import {
  Ban,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Download,
  Loader2,
  ShieldAlert,
  Wrench,
  X,
  XCircle,
} from 'lucide-react'
import type { ToolCallItem, ToolCallStatus } from '../../types/api'
import { approvalsApi, downloadAuthenticatedFile } from '../../api/endpoints'
import { ApiError } from '../../api/client'
import { formatDateTime, formatDuration, safeJsonStringify } from '../../lib/format'
import type { BotAccent } from '../../lib/rooms'
import { Badge, type BadgeTone } from '../ui/Badge'
import { Button } from '../ui/Button'

const statusMeta: Record<ToolCallStatus, { label: string; tone: BadgeTone; icon: typeof Wrench }> = {
  running: { label: 'Running', tone: 'sky', icon: Loader2 },
  done: { label: 'Done', tone: 'emerald', icon: CheckCircle2 },
  error: { label: 'Error', tone: 'rose', icon: XCircle },
  awaiting_approval: { label: 'Approval required', tone: 'amber', icon: ShieldAlert },
  pending: { label: 'Pending', tone: 'amber', icon: Clock },
  approved: { label: 'Approved', tone: 'emerald', icon: CheckCircle2 },
  denied: { label: 'Denied', tone: 'slate', icon: Ban },
  expired: { label: 'Expired', tone: 'rose', icon: Clock },
}

export interface ToolCallCardProps {
  toolCall: ToolCallItem
  botName?: string | null
  botAccent?: BotAccent
  defaultExpanded?: boolean
  onApprovalDecision?: (toolCallId: string, approvalId: string, decision: 'approved' | 'denied' | 'expired') => void
}

function isPendingStatus(status: ToolCallStatus): boolean {
  return status === 'awaiting_approval' || status === 'pending'
}

export function ToolCallCard({
  toolCall,
  botName,
  botAccent,
  defaultExpanded = false,
  onApprovalDecision,
}: ToolCallCardProps) {
  const [decided, setDecided] = useState<{
    approvalId: string
    status: 'approved' | 'denied' | 'expired'
  } | null>(null)
  const [submitting, setSubmitting] = useState<'approve' | 'deny' | null>(null)
  const [approvalError, setApprovalError] = useState<string | null>(null)
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)

  const localStatus: ToolCallStatus =
    isPendingStatus(toolCall.status) &&
    toolCall.approval_id &&
    decided?.approvalId === toolCall.approval_id
      ? decided.status
      : toolCall.status

  const expanded = userExpanded ?? (defaultExpanded || isPendingStatus(localStatus))

  const meta = statusMeta[localStatus] ?? statusMeta.running
  const StatusIcon = meta.icon
  const duration = formatDuration(toolCall.duration_ms, toolCall.started_at, toolCall.finished_at)
  const argsText = safeJsonStringify(toolCall.arguments)
  const outputText =
    toolCall.output === undefined || toolCall.output === null
      ? ''
      : safeJsonStringify(toolCall.output)

  const canDecide = isPendingStatus(localStatus) && Boolean(toolCall.approval_id)

  const handleDownloadOutput = () => {
    if (!toolCall.output_file_id) return
    setDownloadError(null)
    void downloadAuthenticatedFile({
      id: toolCall.output_file_id,
      original_name: `${toolCall.name}-output.txt`,
    }).catch((err: unknown) => {
      setDownloadError(err instanceof Error ? err.message : 'Failed to download output file.')
    })
  }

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

  const commandPreview =
    toolCall.arguments &&
    typeof toolCall.arguments === 'object' &&
    typeof (toolCall.arguments as Record<string, unknown>).command === 'string'
      ? ((toolCall.arguments as Record<string, unknown>).command as string)
      : null

  return (
    <div
      data-testid={`tool-call-card-${toolCall.id}`}
      className="my-2 overflow-hidden rounded-xl border border-slate-200 bg-slate-50/80 dark:border-slate-700/80 dark:bg-slate-900/70"
    >
      <button
        type="button"
        onClick={() => setUserExpanded(!expanded)}
        aria-expanded={expanded}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs transition-colors hover:bg-slate-100 dark:hover:bg-slate-800/80"
      >
        {expanded ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        )}
        <Wrench className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
        {(botName || toolCall.bot_name) && (
          <span
            data-testid={`tool-call-bot-${toolCall.id}`}
            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold ring-1 ${
              botAccent?.badge ??
              'bg-slate-100 text-slate-700 ring-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-700'
            }`}
          >
            {botName || toolCall.bot_name}
          </span>
        )}
        <span className="truncate font-mono font-semibold text-slate-800 dark:text-slate-100">
          {toolCall.name}
        </span>
        <Badge tone={meta.tone} className="ml-auto shrink-0">
          <StatusIcon
            className={`h-3 w-3 ${localStatus === 'running' ? 'animate-spin' : ''}`}
          />
          {meta.label}
        </Badge>
        {duration && (
          <span className="shrink-0 font-mono text-[10px] text-slate-500 dark:text-slate-400">
            {duration}
          </span>
        )}
      </button>

      {expanded && (
        <div className="space-y-2.5 border-t border-slate-200 px-3 py-2.5 text-xs dark:border-slate-700/80">
          {commandPreview && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Command
              </div>
              <pre className="max-h-32 overflow-auto rounded-lg bg-slate-900 p-2 font-mono text-[11px] text-emerald-300 dark:bg-slate-950">
                {commandPreview}
              </pre>
            </div>
          )}

          {argsText && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Arguments
              </div>
              <pre className="max-h-48 overflow-auto rounded-lg bg-white p-2 font-mono text-[11px] text-slate-800 ring-1 ring-slate-200 dark:bg-slate-950 dark:text-slate-200 dark:ring-slate-800">
                {argsText}
              </pre>
            </div>
          )}

          {isPendingStatus(localStatus) && (
            <div
              data-testid={`tool-approval-panel-${toolCall.id}`}
              className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-[11px] text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-100"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 font-semibold">
                  <ShieldAlert className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
                  <span>Approval required to execute this tool</span>
                </div>
                {toolCall.expires_at && (
                  <span className="text-[10px] text-amber-800/80 dark:text-amber-300/80">
                    Expires {formatDateTime(toolCall.expires_at)}
                  </span>
                )}
              </div>

              {toolCall.approval_id && (
                <div className="mt-1 font-mono text-[10px] opacity-75">
                  ID: {toolCall.approval_id}
                </div>
              )}

              {canDecide ? (
                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="primary"
                    disabled={submitting !== null}
                    onClick={() => void handleApproval('approve')}
                  >
                    {submitting === 'approve' ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Check className="h-3.5 w-3.5" />
                    )}
                    {submitting === 'approve' ? 'Approving…' : 'Approve'}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="danger"
                    disabled={submitting !== null}
                    onClick={() => void handleApproval('deny')}
                  >
                    {submitting === 'deny' ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <X className="h-3.5 w-3.5" />
                    )}
                    {submitting === 'deny' ? 'Denying…' : 'Deny'}
                  </Button>
                </div>
              ) : (
                <p className="mt-2 text-[11px] opacity-80">
                  Waiting for approval identifier from the server…
                </p>
              )}
            </div>
          )}

          {approvalError && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-2 text-[11px] text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
            >
              {approvalError}
            </div>
          )}

          {toolCall.error && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-rose-600 dark:text-rose-400">
                Error
              </div>
              <pre className="max-h-48 overflow-auto rounded-lg bg-rose-50 p-2 font-mono text-[11px] text-rose-800 ring-1 ring-rose-200 dark:bg-rose-950/60 dark:text-rose-200 dark:ring-rose-900">
                {toolCall.error}
              </pre>
            </div>
          )}

          {outputText && (
            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Output
                </span>
                <div className="flex items-center gap-2">
                  {toolCall.truncated && <Badge tone="amber">Truncated</Badge>}
                  {toolCall.output_file_id && (
                    <button
                      type="button"
                      onClick={handleDownloadOutput}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                    >
                      <Download className="h-3 w-3" />
                      Full output
                    </button>
                  )}
                </div>
              </div>
              <pre className="max-h-60 overflow-auto rounded-lg bg-white p-2 font-mono text-[11px] text-slate-800 ring-1 ring-slate-200 dark:bg-slate-950 dark:text-slate-200 dark:ring-slate-800">
                {outputText}
              </pre>
              {downloadError && (
                <p role="alert" className="mt-1 text-[11px] text-rose-600 dark:text-rose-400">
                  {downloadError}
                </p>
              )}
            </div>
          )}

          {!outputText && toolCall.output_file_id && (
            <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950">
              <span className="text-[11px] text-slate-600 dark:text-slate-300">
                Output saved to file
                {toolCall.truncated && <Badge tone="amber" className="ml-2">Truncated</Badge>}
              </span>
              <button
                type="button"
                onClick={handleDownloadOutput}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-600 hover:underline dark:text-indigo-400"
              >
                <Download className="h-3 w-3" />
                Full output
              </button>
            </div>
          )}

          {!argsText && !outputText && !toolCall.error && localStatus === 'running' && (
            <p className="text-[11px] italic text-slate-500 dark:text-slate-400">
              Executing tool…
            </p>
          )}
        </div>
      )}
    </div>
  )
}
