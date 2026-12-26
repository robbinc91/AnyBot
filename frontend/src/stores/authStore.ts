import { create } from 'zustand'
import type { AuthTokenResponse, SetupStatus, User } from '../types/api'

interface AuthState {
  // Access token is intentionally kept in memory only (never persisted to localStorage).
  // Refresh token lives in an httpOnly cookie managed by the server (§13).
  accessToken: string | null
  user: User | null
  setupStatus: SetupStatus | null
  initialized: boolean
  setSession: (session: AuthTokenResponse) => void
  setAccessToken: (token: string | null) => void
  setUser: (user: User | null) => void
  setSetupStatus: (status: SetupStatus) => void
  setInitialized: (initialized: boolean) => void
  markPasswordChangeRequired: () => void
  clearSession: () => void
}

export const useAuthStore = create<AuthState>((set) => ({
  accessToken: null,
  user: null,
  setupStatus: null,
  initialized: false,
  setSession: (session) =>
    set({
      accessToken: session.access_token,
      user: session.user,
      initialized: true,
    }),
  setAccessToken: (token) => set({ accessToken: token }),
  setUser: (user) => set({ user }),
  setSetupStatus: (status) => set({ setupStatus: status }),
  setInitialized: (initialized) => set({ initialized }),
  markPasswordChangeRequired: () =>
    set((state) => ({
      user: state.user ? { ...state.user, must_change_password: true } : state.user,
    })),
  clearSession: () =>
    set({
      accessToken: null,
      user: null,
    }),
}))
