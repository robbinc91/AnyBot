import { useState } from 'react'
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  Loader2,
  ShieldAlert,
  Wrench,
  XCircle,
  Ban,
} from 'lucide-react'
import type { ToolCallItem, ToolCallStatus } from '../../types/api'
import { downloadAuthenticatedFile } from '../../api/endpoints'
import { formatDuration, safeJsonStringify } from '../../lib/format'
import { Badge, type BadgeTone } from '../ui/Badge'

const statusMeta: Record<ToolCallStatus, { label: string; tone: BadgeTone; icon: typeof Wrench }> = {
  running: { label: 'Running', tone: 'sky', icon: Loader2 },
  done: { label: 'Done', tone: 'emerald', icon: CheckCircle2 },
  error: { label: 'Error', tone: 'rose', icon: XCircle },
  awaiting_approval: { label: 'Approval required', tone: 'amber', icon: ShieldAlert },
  denied: { label: 'Denied', tone: 'slate', icon: Ban },
}

export function ToolCallCard({
  toolCall,
  defaultExpanded = false,
}: {
  toolCall: ToolCallItem
  defaultExpanded?: boolean
}) {
  const [expanded, setExpanded] = useState(
    defaultExpanded || toolCall.status === 'awaiting_approval',
  )
  const meta = statusMeta[toolCall.status] ?? statusMeta.running
  const StatusIcon = meta.icon
  const duration = formatDuration(toolCall.duration_ms, toolCall.started_at, toolCall.finished_at)
  const argsText = safeJsonStringify(toolCall.arguments)
  const outputText =
    toolCall.output === undefined || toolCall.output === null
      ? ''
      : safeJsonStringify(toolCall.output)

  const handleDownloadOutput = () => {
    if (!toolCall.output_file_id) return
    void downloadAuthenticatedFile({
      id: toolCall.output_file_id,
      original_name: `${toolCall.name}-output.txt`,
    })
  }

  return (
    <div
      data-testid={`tool-call-card-${toolCall.id}`}
      className="my-2 overflow-hidden rounded-xl border border-slate-200 bg-slate-50/80 dark:border-slate-700/80 dark:bg-slate-900/70"
    >
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        aria-expanded={expanded}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs transition-colors hover:bg-slate-100 dark:hover:bg-slate-800/80"
      >
        {expanded ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        )}
        <Wrench className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
        <span className="truncate font-mono font-semibold text-slate-800 dark:text-slate-100">
          {toolCall.name}
        </span>
        <Badge tone={meta.tone} className="ml-auto shrink-0">
          <StatusIcon
            className={`h-3 w-3 ${toolCall.status === 'running' ? 'animate-spin' : ''}`}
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

          {toolCall.status === 'awaiting_approval' && (
            <div className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
              Tool approval controls will be active when Milestone 2 agentic execution is enabled.
              {toolCall.approval_id && (
                <span className="ml-1 font-mono opacity-75">({toolCall.approval_id})</span>
              )}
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
                  {toolCall.truncated && (
                    <Badge tone="amber">Truncated</Badge>
                  )}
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
            </div>
          )}

          {!argsText && !outputText && !toolCall.error && toolCall.status === 'running' && (
            <p className="text-[11px] italic text-slate-500 dark:text-slate-400">
              Executing tool…
            </p>
          )}
        </div>
      )}
    </div>
  )
}
