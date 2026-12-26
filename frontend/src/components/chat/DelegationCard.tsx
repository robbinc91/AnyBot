import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowRightLeft,
  Ban,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  ExternalLink,
  Loader2,
  TimerOff,
  XCircle,
} from 'lucide-react'
import type { Bot, DelegationRecord, DelegationStatus, ToolCallItem } from '../../types/api'
import { extractDelegationInfo, type BotAccent } from '../../lib/rooms'
import { formatDuration, safeJsonStringify } from '../../lib/format'
import { Badge, type BadgeTone } from '../ui/Badge'

const delegationStatusMeta: Record<
  DelegationStatus,
  { label: string; tone: BadgeTone; icon: typeof Clock; spin?: boolean }
> = {
  queued: { label: 'Queued', tone: 'amber', icon: Clock },
  running: { label: 'Running', tone: 'sky', icon: Loader2, spin: true },
  completed: { label: 'Completed', tone: 'emerald', icon: CheckCircle2 },
  failed: { label: 'Failed', tone: 'rose', icon: XCircle },
  timed_out: { label: 'Timed out', tone: 'rose', icon: TimerOff },
  cancelled: { label: 'Cancelled', tone: 'slate', icon: Ban },
}

export interface DelegationCardProps {
  toolCall: ToolCallItem
  delegation?: DelegationRecord | null
  botMap?: Map<string, Bot>
  callerBotName?: string | null
  callerBotAccent?: BotAccent
  defaultExpanded?: boolean
}

export function DelegationCard({
  toolCall,
  delegation,
  botMap,
  callerBotName,
  callerBotAccent,
  defaultExpanded = false,
}: DelegationCardProps) {
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)
  const info = extractDelegationInfo(toolCall, delegation, botMap)
  const expanded =
    userExpanded ?? (defaultExpanded || info.status === 'failed' || info.status === 'timed_out')

  const meta = delegationStatusMeta[info.status] ?? delegationStatusMeta.running
  const StatusIcon = meta.icon
  const duration = formatDuration(
    delegation?.duration_ms ?? toolCall.duration_ms,
    delegation?.created_at ?? toolCall.started_at,
    delegation?.completed_at ?? toolCall.finished_at,
  )

  const attributedCaller = callerBotName || toolCall.bot_name || delegation?.caller_bot_name || null
  const rawArgs = info.rawArgsFallback ? safeJsonStringify(info.rawArgsFallback) : null

  return (
    <div
      data-testid={`delegation-card-${toolCall.id}`}
      data-delegation-status={info.status}
      data-delegation-mode={info.mode}
      className="my-2 overflow-hidden rounded-xl border border-indigo-200/80 bg-indigo-50/40 dark:border-indigo-900/70 dark:bg-indigo-950/25"
    >
      <button
        type="button"
        onClick={() => setUserExpanded(!expanded)}
        aria-expanded={expanded}
        className="flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left text-xs transition-colors hover:bg-indigo-50 dark:hover:bg-indigo-950/50"
      >
        {expanded ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        )}
        <ArrowRightLeft className="h-3.5 w-3.5 shrink-0 text-indigo-600 dark:text-indigo-400" />
        {attributedCaller && (
          <span
            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold ring-1 ${
              callerBotAccent?.badge ??
              'bg-slate-100 text-slate-700 ring-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-700'
            }`}
          >
            {attributedCaller}
          </span>
        )}
        <span className="truncate font-medium text-slate-700 dark:text-slate-300">
          Delegated to{' '}
          <strong className="font-semibold text-slate-900 dark:text-slate-100">
            {info.targetBotName}
          </strong>
        </span>
        <Badge tone="indigo" className="shrink-0 uppercase tracking-wide text-[10px]">
          {info.mode}
        </Badge>
        <Badge tone={meta.tone} className="ml-auto shrink-0">
          <StatusIcon className={`h-3 w-3 ${meta.spin ? 'animate-spin' : ''}`} />
          {meta.label}
        </Badge>
        {duration && (
          <span className="shrink-0 font-mono text-[10px] text-slate-500 dark:text-slate-400">
            {duration}
          </span>
        )}
      </button>

      {expanded && (
        <div className="space-y-2.5 border-t border-indigo-200/70 bg-white/80 px-3 py-2.5 text-xs dark:border-indigo-900/60 dark:bg-slate-950/60">
          {info.task && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Task
              </div>
              <p className="whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-2 text-[12px] text-slate-800 ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-200 dark:ring-slate-800">
                {info.task}
              </p>
            </div>
          )}

          {info.context && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Context
              </div>
              <p className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-2 text-[11px] text-slate-700 ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-300 dark:ring-slate-800">
                {info.context}
              </p>
            </div>
          )}

          {!info.task && rawArgs && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Arguments
              </div>
              <pre className="max-h-48 overflow-auto rounded-lg bg-slate-50 p-2 font-mono text-[11px] text-slate-800 ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-200 dark:ring-slate-800">
                {rawArgs}
              </pre>
            </div>
          )}

          {info.errorText && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-rose-600 dark:text-rose-400">
                Error
              </div>
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-rose-50 p-2 font-mono text-[11px] text-rose-800 ring-1 ring-rose-200 dark:bg-rose-950/60 dark:text-rose-200 dark:ring-rose-900">
                {info.errorText}
              </pre>
            </div>
          )}

          {info.outputText && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Response
              </div>
              <div className="max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-2 text-[12px] text-slate-800 ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-200 dark:ring-slate-800">
                {info.outputText}
              </div>
            </div>
          )}

          {!info.outputText && !info.errorText && info.status === 'queued' && (
            <p className="text-[11px] text-amber-800 dark:text-amber-300">
              {info.mode === 'async'
                ? 'Handoff queued for asynchronous execution.'
                : 'Waiting in queue to start…'}
            </p>
          )}

          {!info.outputText && !info.errorText && info.status === 'cancelled' && (
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Delegation was cancelled before completion.
            </p>
          )}

          {!info.outputText && !info.errorText && info.rawOutputFallback && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Output
              </div>
              <pre className="max-h-48 overflow-auto rounded-lg bg-slate-50 p-2 font-mono text-[11px] text-slate-800 ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-200 dark:ring-slate-800">
                {info.rawOutputFallback}
              </pre>
            </div>
          )}

          {!info.outputText && !info.errorText && info.status === 'running' && (
            <p className="text-[11px] italic text-slate-500 dark:text-slate-400">
              Waiting for {info.targetBotName} to respond…
            </p>
          )}

          {info.targetConversationId && (
            <div className="pt-0.5">
              <Link
                to={`/c/${info.targetConversationId}`}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-600 hover:underline dark:text-indigo-400"
              >
                <ExternalLink className="h-3 w-3" />
                Open target conversation
              </Link>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
