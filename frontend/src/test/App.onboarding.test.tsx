import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import React from 'react'

const status = vi.hoisted(() => ({
  onboarding: { completed: false, has_sonarr: false, has_radarr: false },
  setup: { wizard_completed: false },
}))

vi.mock('@/hooks/useSystemApi', async (original) => ({
  ...(await original<typeof import('@/hooks/useSystemApi')>()),
  useOnboardingStatus: () => ({ data: status.onboarding, isLoading: false }),
  useSetupStatus: () => ({ data: status.setup, isLoading: false }),
}))
vi.mock('@/contexts/WebSocketContext', () => ({
  WebSocketProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))
vi.mock('@/hooks/useWebSocket', () => ({ useWebSocket: () => ({}) }))
vi.mock('@/components/auth/AuthGuard', () => ({
  AuthGuard: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))
vi.mock('@/components/layout/IconSidebar', () => ({ IconSidebar: () => <nav data-testid="icon-sidebar" /> }))
vi.mock('@/components/layout/BottomNav', () => ({ BottomNav: () => <nav data-testid="bottom-nav" /> }))
vi.mock('@/components/layout/StatusBar', () => ({ StatusBar: () => <div data-testid="status-bar" /> }))
vi.mock('@/components/quick-actions/QuickActionsFAB', () => ({ QuickActionsFAB: () => <div data-testid="fab" /> }))
vi.mock('@/hooks/useKeyboardShortcuts', () => ({ useKeyboardShortcuts: vi.fn() }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string) => k, i18n: { language: 'en', changeLanguage: vi.fn() } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
  Trans: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))
vi.mock('@/pages/Onboarding', () => ({ default: () => <div>Wizard</div> }))
vi.mock('@/pages/Library', () => ({ LibraryPage: () => <div>Library</div> }))

const CHROME = ['icon-sidebar', 'bottom-nav', 'status-bar', 'fab']

async function open(path: string) {
  window.history.pushState({}, '', path)
  const { default: App } = await import('@/App')
  return render(<App />)
}

describe('setup wizard shell', () => {
  beforeEach(() => {
    cleanup()
    localStorage.clear()
  })

  it('sends a first run from any route into the wizard, without app chrome', async () => {
    const { useKeyboardShortcuts } = await import('@/hooks/useKeyboardShortcuts')
    await open('/library')

    expect(await screen.findByText('Wizard')).toBeInTheDocument()
    expect(window.location.pathname).toBe('/onboarding')
    for (const id of CHROME) expect(screen.queryByTestId(id)).toBeNull()
    vi.mocked(useKeyboardShortcuts).mockClear()
    cleanup()
    await open('/onboarding')
    await screen.findByText('Wizard')
    expect(useKeyboardShortcuts).not.toHaveBeenCalled()
  })

  it('leaves an install with Sonarr where it is, with its navigation', async () => {
    status.onboarding = { completed: false, has_sonarr: true, has_radarr: false }
    await open('/library')

    expect(await screen.findByText('Library')).toBeInTheDocument()
    expect(screen.getByTestId('icon-sidebar')).toBeInTheDocument()
  })
})
