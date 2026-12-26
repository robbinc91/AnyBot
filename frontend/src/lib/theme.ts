export type ThemePreference = 'system' | 'light' | 'dark'

export const THEME_STORAGE_KEY = 'anybot-theme'

export function readStoredTheme(): ThemePreference {
  try {
    const val = localStorage.getItem(THEME_STORAGE_KEY)
    if (val === 'light' || val === 'dark' || val === 'system') return val
  } catch {
    // ignore storage errors
  }
  return 'system'
}

export function resolveDark(pref: ThemePreference): boolean {
  if (pref === 'dark') return true
  if (pref === 'light') return false
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    return window.matchMedia('(prefers-color-scheme: dark)').matches
  }
  return false
}

export function applyTheme(pref: ThemePreference): void {
  if (typeof document === 'undefined') return
  const isDark = resolveDark(pref)
  document.documentElement.classList.toggle('dark', isDark)
  document.documentElement.style.colorScheme = isDark ? 'dark' : 'light'
}

export function persistTheme(pref: ThemePreference): void {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, pref)
  } catch {
    // ignore storage errors
  }
}
