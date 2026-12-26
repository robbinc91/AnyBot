import { useEffect } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { applyTheme } from './lib/theme'
import { useUiStore } from './stores/uiStore'
import { AuthGate } from './features/auth/AuthGate'
import { SetupPage } from './features/auth/SetupPage'
import { LoginPage } from './features/auth/LoginPage'
import { RegisterPage } from './features/auth/RegisterPage'
import { ChangePasswordPage } from './features/auth/ChangePasswordPage'
import { ChatPage } from './features/chat/ChatPage'
import { RoomsPage } from './features/rooms/RoomsPage'
import { BotsPage } from './features/bots/BotsPage'
import { MemoriesPage } from './features/memories/MemoriesPage'
import { RoutinesPage } from './features/routines/RoutinesPage'
import { McpPage } from './features/mcp/McpPage'
import { ProvidersPage } from './features/providers/ProvidersPage'
import { AdminPage } from './features/admin/AdminPage'
import { ProfilePage } from './features/profile/ProfilePage'
import { ToastContainer } from './components/ui/Toast'

export default function App() {
  const theme = useUiStore((s) => s.theme)
  const setIsOnline = useUiStore((s) => s.setIsOnline)

  // Keep DOM theme synced with preference and OS color-scheme changes
  useEffect(() => {
    applyTheme(theme)
    if (theme !== 'system' || typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => applyTheme('system')
    mq.addEventListener?.('change', onChange)
    return () => mq.removeEventListener?.('change', onChange)
  }, [theme])

  // Global online/offline connectivity listener (AC-6.4)
  useEffect(() => {
    const onOnline = () => setIsOnline(true)
    const onOffline = () => setIsOnline(false)
    window.addEventListener('online', onOnline)
    window.addEventListener('offline', onOffline)
    return () => {
      window.removeEventListener('online', onOnline)
      window.removeEventListener('offline', onOffline)
    }
  }, [setIsOnline])

  return (
    <>
      <AuthGate>
        <Routes>
          <Route path="/setup" element={<SetupPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/change-password" element={<ChangePasswordPage />} />
          <Route path="/" element={<ChatPage />} />
          <Route path="/c/:conversationId" element={<ChatPage />} />
          <Route path="/rooms" element={<RoomsPage />} />
          <Route path="/rooms/:roomId" element={<RoomsPage />} />
          <Route path="/bots" element={<BotsPage />} />
          <Route path="/memories" element={<MemoriesPage />} />
          <Route path="/routines" element={<RoutinesPage />} />
          <Route path="/mcp" element={<McpPage />} />
          <Route path="/providers" element={<ProvidersPage />} />
          <Route path="/admin" element={<AdminPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthGate>
      <ToastContainer />
    </>
  )
}
