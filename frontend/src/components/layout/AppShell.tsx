import type { ReactNode } from 'react'
import { useEffect } from 'react'
import { Menu, PanelLeft, PanelRight, X } from 'lucide-react'
import { useUiStore } from '../../stores/uiStore'
import { Sidebar } from './Sidebar'
import { OfflineBanner } from './OfflineBanner'
import { ThemeToggle } from '../ui/ThemeToggle'

export interface AppShellProps {
  title?: string
  headerActions?: ReactNode
  inspector?: ReactNode
  onRetryConnection?: () => void
  children: ReactNode
}

export function AppShell({
  title = 'AnyBot',
  headerActions,
  inspector,
  onRetryConnection,
  children,
}: AppShellProps) {
  const sidebarOpen = useUiStore((s) => s.sidebarOpen)
  const toggleSidebar = useUiStore((s) => s.toggleSidebar)
  const inspectorOpen = useUiStore((s) => s.inspectorOpen)
  const toggleInspector = useUiStore((s) => s.toggleInspector)
  const mobileDrawerOpen = useUiStore((s) => s.mobileDrawerOpen)
  const setMobileDrawerOpen = useUiStore((s) => s.setMobileDrawerOpen)

  // Close mobile drawer on Escape
  useEffect(() => {
    if (!mobileDrawerOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMobileDrawerOpen(false)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [mobileDrawerOpen, setMobileDrawerOpen])

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Desktop collapsible sidebar */}
      <aside
        aria-label="Sidebar navigation"
        className={`hidden shrink-0 border-r border-slate-200 transition-all duration-200 dark:border-slate-800 md:block ${
          sidebarOpen ? 'w-72' : 'w-0 overflow-hidden border-r-0'
        }`}
      >
        <div className="h-full w-72">
          <Sidebar />
        </div>
      </aside>

      {/* Mobile slide-over drawer */}
      {mobileDrawerOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <div
            className="fixed inset-0 bg-slate-950/60 backdrop-blur-[1px]"
            onClick={() => setMobileDrawerOpen(false)}
          />
          <div className="relative z-10 flex h-full w-72 max-w-[82vw] flex-col shadow-2xl">
            <Sidebar onNavigate={() => setMobileDrawerOpen(false)} />
            <button
              type="button"
              onClick={() => setMobileDrawerOpen(false)}
              aria-label="Close navigation menu"
              className="absolute top-3 -right-10 flex h-8 w-8 items-center justify-center rounded-full bg-white text-slate-800 shadow-lg dark:bg-slate-900 dark:text-slate-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {/* Main area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-13 shrink-0 items-center justify-between gap-2 border-b border-slate-200 bg-white/95 px-3 backdrop-blur dark:border-slate-800 dark:bg-slate-950/95">
          <div className="flex min-w-0 items-center gap-2">
            {/* Mobile drawer toggle */}
            <button
              type="button"
              onClick={() => setMobileDrawerOpen(true)}
              aria-label="Open navigation menu"
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 md:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            {/* Desktop sidebar toggle */}
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
              className="hidden h-9 w-9 shrink-0 items-center justify-center rounded-lg text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 md:inline-flex"
            >
              <PanelLeft className="h-4 w-4" />
            </button>
            <h1 className="truncate text-sm font-semibold text-slate-900 dark:text-slate-100">
              {title}
            </h1>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {headerActions}
            <div className="md:hidden">
              <ThemeToggle />
            </div>
            {inspector && (
              <button
                type="button"
                onClick={toggleInspector}
                aria-label={inspectorOpen ? 'Close inspector' : 'Open inspector'}
                aria-pressed={inspectorOpen}
                className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                <PanelRight className="h-4 w-4" />
              </button>
            )}
          </div>
        </header>

        <OfflineBanner onRetry={onRetryConnection} />

        <div className="flex min-h-0 flex-1 overflow-hidden">
          <main className="flex min-w-0 flex-1 flex-col overflow-hidden">{children}</main>

          {inspector && inspectorOpen && (
            <div className="hidden w-80 shrink-0 lg:block">{inspector}</div>
          )}
        </div>
      </div>

      {/* Mobile / tablet inspector drawer */}
      {inspector && inspectorOpen && (
        <div
          className="fixed inset-0 z-40 flex justify-end lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Conversation inspector"
        >
          <div
            className="fixed inset-0 bg-slate-950/60"
            onClick={toggleInspector}
          />
          <div className="relative z-10 h-full w-80 max-w-[88vw] shadow-2xl">{inspector}</div>
        </div>
      )}
    </div>
  )
}
