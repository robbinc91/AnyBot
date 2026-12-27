import { AlertTriangle, CheckCircle2, Crown, GitBranch, Square, User as UserIcon } from 'lucide-react'
import type { Bot, DelegationRecord, FileRecord, Message } from '../../types/api'
import { isManagementTool, type BotAccent } from '../../lib/rooms'
import { MarkdownRenderer } from './MarkdownRenderer'
import { ToolCallCard } from './ToolCallCard'
import { DelegationCard } from './DelegationCard'
import { ManagementActionCard } from './ManagementActionCard'
import { FileAttachmentCard } from './FileAttachment'
import { Badge } from '../ui/Badge'
import { BotAvatar } from '../common/BotAvatar'

export interface MessageBubbleProps {
  message: Message
  botName?: string
  botAvatar?: string | null
  botAccent?: BotAccent
  showBotBadge?: boolean
  isLeader?: boolean
  botMap?: Map<string, Bot>
  delegationsById?: Map<string, DelegationRecord>
  attachedFiles?: FileRecord[]
  onApprovalDecision?: (
    messageId: string,
    toolCallId: string,
    approvalId: string,
    decision: 'approved' | 'denied' | 'expired',
  ) => void
}

function formatStepLabel(stepIndex?: number | null, stepTitle?: string | null): string | null {
  const hasIndex = typeof stepIndex === 'number' && Number.isFinite(stepIndex) && stepIndex >= 0
  const cleanTitle = stepTitle?.trim() || null
  if (hasIndex && cleanTitle) return `Step ${stepIndex + 1} · ${cleanTitle}`
  if (hasIndex) return `Step ${stepIndex + 1}`
  if (cleanTitle) return cleanTitle
  return null
}

export function MessageBubble({
  message,
  botName = 'Assistant',
  botAvatar,
  botAccent,
  showBotBadge = false,
  isLeader = false,
  botMap,
  delegationsById,
  attachedFiles = [],
  onApprovalDecision,
}: MessageBubbleProps) {
  const isUser = message.role === 'user'
  const isStreaming = message.status === 'streaming' || message.status === 'pending'
  const files = message.files && message.files.length > 0 ? message.files : attachedFiles
  const resolvedBotName = message.sender_bot_name || botName
  const isFinalAnswer = !isUser && message.team_role === 'final_answer'
  const isLeaderPlan = !isUser && message.team_role === 'leader_plan'
  const isMemberContribution = !isUser && message.team_role === 'member'
  const stepLabel = formatStepLabel(message.workflow_step_index, message.workflow_step_title)

  if (message.role === 'system') {
    return (
      <div className="mx-auto my-2 max-w-2xl rounded-xl border border-slate-200 bg-slate-100/70 px-3 py-2 text-center text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
        {message.content}
      </div>
    )
  }

  return (
    <article
      data-testid={`message-${message.role}`}
      data-message-id={message.id}
      data-sender-bot-id={message.sender_bot_id ?? undefined}
      data-team-role={message.team_role ?? undefined}
      className={`flex w-full gap-3 ${isUser ? 'justify-end' : 'justify-start'}`}
    >
      {!isUser && (
        <BotAvatar
          icon={botAvatar}
          name={resolvedBotName}
          className={`mt-0.5 h-8 w-8 rounded-xl text-base font-semibold ${
            botAccent?.avatar ??
            'bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300'
          }`}
          iconClassName="h-4 w-4"
        />
      )}

      <div
        className={`flex max-w-[85%] flex-col gap-1.5 md:max-w-[78%] ${isUser ? 'items-end' : 'items-start'}`}
      >
        <div className="flex flex-wrap items-center gap-2 px-1 text-[11px] text-slate-500 dark:text-slate-400">
          {isUser ? (
            <span className="font-medium text-slate-700 dark:text-slate-300">You</span>
          ) : showBotBadge && botAccent ? (
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${botAccent.badge}`}
            >
              {isLeader && <Crown className="h-3 w-3 shrink-0" aria-label="Team leader" />}
              {resolvedBotName}
            </span>
          ) : (
            <span className={`font-medium ${botAccent?.name ?? 'text-slate-700 dark:text-slate-300'}`}>
              {resolvedBotName}
            </span>
          )}
          {isFinalAnswer && (
            <Badge tone="emerald" className="font-semibold">
              <CheckCircle2 className="h-3 w-3" />
              Final Answer
            </Badge>
          )}
          {isLeaderPlan && <Badge tone="indigo">Leader Plan</Badge>}
          {isMemberContribution && (
            <Badge tone="sky">
              <GitBranch className="h-3 w-3" />
              {stepLabel ?? 'Member Contribution'}
            </Badge>
          )}
          {!isMemberContribution && !isFinalAnswer && !isLeaderPlan && stepLabel && (
            <Badge tone="slate">
              <GitBranch className="h-3 w-3" />
              {stepLabel}
            </Badge>
          )}
          {!isUser && message.model_id && (
            <span className="font-mono text-[10px] opacity-80">{message.model_id}</span>
          )}
          {message.status === 'stopped' && (
            <Badge tone="amber">
              <Square className="h-2.5 w-2.5 fill-current" />
              Stopped
            </Badge>
          )}
          {message.status === 'error' && <Badge tone="rose">Error</Badge>}
        </div>

        {message.notice && (
          <div
            role="note"
            className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/70 dark:bg-amber-950/50 dark:text-amber-200"
          >
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>{message.notice}</span>
          </div>
        )}

        <div
          className={`w-full rounded-2xl px-4 py-2.5 ${
            isUser
              ? 'bg-indigo-600 text-white dark:bg-indigo-500'
              : isFinalAnswer
                ? 'border border-emerald-300 border-l-4 border-l-emerald-500 bg-emerald-50/40 text-slate-900 shadow-sm ring-1 ring-emerald-200/80 dark:border-emerald-800 dark:border-l-emerald-400 dark:bg-emerald-950/30 dark:text-slate-100 dark:ring-emerald-900/60'
                : `border border-slate-200 bg-white text-slate-900 shadow-xs dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100 ${
                    showBotBadge && botAccent ? `border-l-4 ${botAccent.border}` : ''
                  }`
          }`}
        >
          {isUser ? (
            <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
              {message.content}
            </p>
          ) : (
            <>
              {message.tool_calls && message.tool_calls.length > 0 && (
                <div className="mb-2">
                  {message.tool_calls.map((tc) => {
                    if (tc.name === 'delegate_to_bot' || tc.name === 'message_bot') {
                      const matchedDelegation = tc.delegation_id
                        ? delegationsById?.get(tc.delegation_id) ?? null
                        : null
                      return (
                        <DelegationCard
                          key={tc.id}
                          toolCall={tc}
                          delegation={matchedDelegation}
                          botMap={botMap}
                          callerBotName={showBotBadge ? resolvedBotName : tc.bot_name}
                          callerBotAccent={showBotBadge ? botAccent : undefined}
                        />
                      )
                    }
                    if (isManagementTool(tc.name)) {
                      return (
                        <ManagementActionCard
                          key={tc.id}
                          toolCall={tc}
                          botName={showBotBadge ? resolvedBotName : tc.bot_name}
                          botAccent={showBotBadge ? botAccent : undefined}
                          onApprovalDecision={
                            onApprovalDecision
                              ? (toolCallId, approvalId, decision) =>
                                  onApprovalDecision(message.id, toolCallId, approvalId, decision)
                              : undefined
                          }
                        />
                      )
                    }
                    return (
                      <ToolCallCard
                        key={tc.id}
                        toolCall={tc}
                        botName={showBotBadge ? resolvedBotName : tc.bot_name}
                        botAccent={showBotBadge ? botAccent : undefined}
                        onApprovalDecision={
                          onApprovalDecision
                            ? (toolCallId, approvalId, decision) =>
                                onApprovalDecision(message.id, toolCallId, approvalId, decision)
                            : undefined
                        }
                      />
                    )
                  })}
                </div>
              )}

              {message.content ? (
                <MarkdownRenderer content={message.content} streaming={isStreaming} />
              ) : isStreaming ? (
                <div className="flex items-center gap-1.5 py-1 text-xs text-slate-500 dark:text-slate-400">
                  <span className={`h-1.5 w-1.5 animate-pulse rounded-full ${botAccent?.dot ?? 'bg-indigo-500'}`} />
                  <span className={`h-1.5 w-1.5 animate-pulse rounded-full ${botAccent?.dot ?? 'bg-indigo-500'} [animation-delay:150ms]`} />
                  <span className={`h-1.5 w-1.5 animate-pulse rounded-full ${botAccent?.dot ?? 'bg-indigo-500'} [animation-delay:300ms]`} />
                  <span className="ml-1">Thinking…</span>
                </div>
              ) : null}

              {message.error && (
                <div
                  role="alert"
                  className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
                >
                  {message.error}
                </div>
              )}
            </>
          )}
        </div>

        {files.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {files.map((file) => (
              <FileAttachmentCard key={file.id} file={file} />
            ))}
          </div>
        )}
      </div>

      {isUser && (
        <div
          aria-hidden="true"
          className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
        >
          <UserIcon className="h-4 w-4" />
        </div>
      )}
    </article>
  )
}
