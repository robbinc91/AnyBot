import type { ReactNode } from 'react'
import { useEffect, useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { refreshAccessToken } from '../../api/client'
import { authApi } from '../../api/endpoints'
import { useAuthStore } from '../../stores/authStore'
import { Spinner } from '../../components/ui/Spinner'

export function AuthGate({ children }: { children: ReactNode }) {
  const location = useLocation()
  const initialized = useAuthStore((s) => s.initialized)
  const setupStatus = useAuthStore((s) => s.setupStatus)
  const user = useAuthStore((s) => s.user)
  const setSetupStatus = useAuthStore((s) => s.setSetupStatus)
  const setInitialized = useAuthStore((s) => s.setInitialized)
  const setUser = useAuthStore((s) => s.setUser)
  const [bootError, setBootError] = useState<string | null>(null)

  useEffect(() => {
    if (initialized) return
    let active = true

    const bootstrap = async () => {
      try {
        const status = await authApi.setupStatus()
        if (!active) return
        setSetupStatus(status)

        if (!status.needs_setup && !useAuthStore.getState().accessToken) {
          const token = await refreshAccessToken()
          if (token && active && !useAuthStore.getState().user) {
            const me = await authApi.me().catch(() => null)
            if (me && active) setUser(me)
          }
        }
      } catch (err) {
        if (!active) return
        setBootError(err instanceof Error ? err.message : 'Unable to reach AnyBot backend.')
      } finally {
        if (active) setInitialized(true)
      }
    }

    void bootstrap()
    return () => {
      active = false
    }
  }, [initialized, setInitialized, setSetupStatus, setUser])

  if (!initialized) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-3 bg-slate-50 text-slate-600 dark:bg-slate-950 dark:text-slate-400">
        <Spinner label="Connecting to AnyBot…" className="h-7 w-7" />
        <p className="text-xs">Connecting to AnyBot…</p>
      </div>
    )
  }

  if (bootError && !setupStatus && !user) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-3 bg-slate-50 p-6 text-center dark:bg-slate-950">
        <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
          Cannot reach server
        </h1>
        <p className="max-w-sm text-sm text-slate-500 dark:text-slate-400">{bootError}</p>
        <button
          type="button"
          onClick={() => {
            setBootError(null)
            setInitialized(false)
          }}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
        >
          Retry
        </button>
      </div>
    )
  }

  const path = location.pathname

  // 1. First-run setup required
  if (setupStatus?.needs_setup) {
    if (path !== '/setup') return <Navigate to="/setup" replace />
    return <>{children}</>
  }

  // 2. Unauthenticated
  if (!user) {
    if (path === '/setup') return <Navigate to="/login" replace />
    if (path === '/register' && !setupStatus?.allow_registration) {
      return <Navigate to="/login" replace />
    }
    if (path !== '/login' && path !== '/register') {
      return <Navigate to="/login" replace />
    }
    return <>{children}</>
  }

  // 3. Forced password change (§13 ruling)
  if (user.must_change_password) {
    if (path !== '/change-password') return <Navigate to="/change-password" replace />
    return <>{children}</>
  }

  // 4. Authenticated user shouldn't linger on auth pages
  if (path === '/login' || path === '/setup' || path === '/register' || path === '/change-password') {
    return <Navigate to="/" replace />
  }

  return <>{children}</>
}
