import { RefreshCw, WifiOff } from 'lucide-react'
import { useUiStore } from '../../stores/uiStore'

export function OfflineBanner({ onRetry }: { onRetry?: () => void }) {
  const isOnline = useUiStore((s) => s.isOnline)
  const isReconnecting = useUiStore((s) => s.isReconnecting)
  const streamError = useUiStore((s) => s.streamError)
  const setStreamError = useUiStore((s) => s.setStreamError)

  if (isOnline && !isReconnecting && !streamError) return null

  const toneClass = !isOnline
    ? 'border-rose-300 bg-rose-50 text-rose-900 dark:border-rose-900 dark:bg-rose-950/90 dark:text-rose-100'
    : 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/90 dark:text-amber-100'

  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="offline-banner"
      className={`flex items-center justify-between gap-3 border-b px-4 py-2 text-xs font-medium ${toneClass}`}
    >
      <div className="flex items-center gap-2">
        {isReconnecting ? (
          <RefreshCw className="h-3.5 w-3.5 animate-spin shrink-0" />
        ) : (
          <WifiOff className="h-3.5 w-3.5 shrink-0" />
        )}
        <span>
          {!isOnline
            ? 'You are offline. Changes and missed messages will sync automatically when you reconnect.'
            : isReconnecting
              ? 'Reconnecting and syncing missed messages…'
              : streamError}
        </span>
      </div>
      {isOnline && (onRetry || streamError) && (
        <div className="flex items-center gap-2">
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="rounded-md bg-white/80 px-2 py-1 text-[11px] font-semibold text-slate-800 hover:bg-white dark:bg-slate-900/70 dark:text-slate-100 dark:hover:bg-slate-900"
            >
              Retry
            </button>
          )}
          {streamError && !onRetry && (
            <button
              type="button"
              onClick={() => setStreamError(null)}
              className="rounded-md px-2 py-1 text-[11px] opacity-80 hover:opacity-100"
            >
              Dismiss
            </button>
          )}
        </div>
      )}
    </div>
  )
}
