import { create } from 'zustand'
import { applyTheme, persistTheme, readStoredTheme, type ThemePreference } from '../lib/theme'

export interface ToastItem {
  id: string
  tone: 'info' | 'success' | 'warning' | 'error'
  message: string
}

interface UiState {
  theme: ThemePreference
  sidebarOpen: boolean
  inspectorOpen: boolean
  mobileDrawerOpen: boolean
  isOnline: boolean
  isReconnecting: boolean
  streamError: string | null
  toasts: ToastItem[]
  setTheme: (theme: ThemePreference) => void
  cycleTheme: () => void
  setSidebarOpen: (open: boolean) => void
  toggleSidebar: () => void
  setInspectorOpen: (open: boolean) => void
  toggleInspector: () => void
  setMobileDrawerOpen: (open: boolean) => void
  setIsOnline: (online: boolean) => void
  setIsReconnecting: (reconnecting: boolean) => void
  setStreamError: (error: string | null) => void
  pushToast: (message: string, tone?: ToastItem['tone']) => void
  dismissToast: (id: string) => void
}

const initialTheme = typeof window !== 'undefined' ? readStoredTheme() : 'system'

export const useUiStore = create<UiState>((set, get) => ({
  theme: initialTheme,
  sidebarOpen: true,
  inspectorOpen: false,
  mobileDrawerOpen: false,
  isOnline: typeof navigator !== 'undefined' ? navigator.onLine : true,
  isReconnecting: false,
  streamError: null,
  toasts: [],
  setTheme: (theme) => {
    persistTheme(theme)
    applyTheme(theme)
    set({ theme })
  },
  cycleTheme: () => {
    const order: ThemePreference[] = ['system', 'light', 'dark']
    const idx = order.indexOf(get().theme)
    const next = order[(idx + 1) % order.length]
    persistTheme(next)
    applyTheme(next)
    set({ theme: next })
  },
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
  toggleSidebar: () => set((s) => ({ sidebarOpen: !s.sidebarOpen })),
  setInspectorOpen: (open) => set({ inspectorOpen: open }),
  toggleInspector: () => set((s) => ({ inspectorOpen: !s.inspectorOpen })),
  setMobileDrawerOpen: (open) => set({ mobileDrawerOpen: open }),
  setIsOnline: (online) => set({ isOnline: online }),
  setIsReconnecting: (reconnecting) => set({ isReconnecting: reconnecting }),
  setStreamError: (error) => set({ streamError: error }),
  pushToast: (message, tone = 'info') => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
    set((s) => ({ toasts: [...s.toasts.slice(-4), { id, tone, message }] }))
    if (typeof window !== 'undefined') {
      window.setTimeout(() => {
        set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }))
      }, tone === 'error' ? 6000 : 4000)
    }
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}))
