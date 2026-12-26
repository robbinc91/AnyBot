import { beforeEach, describe, expect, it } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeToggle } from '../components/ui/ThemeToggle'
import { OfflineBanner } from '../components/layout/OfflineBanner'
import { useUiStore } from '../stores/uiStore'
import { THEME_STORAGE_KEY } from '../lib/theme'

describe('Theme toggle & Offline banner', () => {
  beforeEach(() => {
    localStorage.clear()
    document.documentElement.classList.remove('dark')
    useUiStore.setState({
      theme: 'light',
      isOnline: true,
      isReconnecting: false,
      streamError: null,
    })
  })

  it('cycles theme preference and persists to localStorage', async () => {
    const user = userEvent.setup()
    render(<ThemeToggle showLabel />)

    const btn = screen.getByRole('button', { name: /theme: light/i })
    await user.click(btn)

    expect(useUiStore.getState().theme).toBe('dark')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)

    await user.click(btn)
    expect(useUiStore.getState().theme).toBe('system')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('system')
  })

  it('shows OfflineBanner when offline and hides when back online', () => {
    render(<OfflineBanner />)
    expect(screen.queryByTestId('offline-banner')).not.toBeInTheDocument()

    act(() => {
      useUiStore.setState({ isOnline: false })
    })
    expect(screen.getByTestId('offline-banner')).toHaveTextContent(/you are offline/i)

    act(() => {
      useUiStore.setState({ isOnline: true, isReconnecting: true })
    })
    expect(screen.getByTestId('offline-banner')).toHaveTextContent(/reconnecting/i)

    act(() => {
      useUiStore.setState({ isReconnecting: false })
    })
    expect(screen.queryByTestId('offline-banner')).not.toBeInTheDocument()
  })
})
