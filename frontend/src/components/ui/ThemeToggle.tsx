import { Monitor, Moon, Sun } from 'lucide-react'
import { useUiStore } from '../../stores/uiStore'
import type { ThemePreference } from '../../lib/theme'

const labels: Record<ThemePreference, string> = {
  system: 'Theme: System',
  light: 'Theme: Light',
  dark: 'Theme: Dark',
}

export function ThemeToggle({ showLabel = false }: { showLabel?: boolean }) {
  const theme = useUiStore((s) => s.theme)
  const cycleTheme = useUiStore((s) => s.cycleTheme)

  const Icon = theme === 'dark' ? Moon : theme === 'light' ? Sun : Monitor

  return (
    <button
      type="button"
      onClick={cycleTheme}
      aria-label={`${labels[theme]}. Click to switch theme`}
      title={labels[theme]}
      className="inline-flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100"
    >
      <Icon className="h-4 w-4" />
      {showLabel && <span className="capitalize">{theme}</span>}
    </button>
  )
}
