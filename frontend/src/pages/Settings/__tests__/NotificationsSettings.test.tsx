/**
 * NotificationsSettings.test.tsx — Tests for the Notifications settings page.
 *
 * Covers:
 * - Renders the page via SettingsDetailLayout
 * - All 3 sections are present (data-testid attributes)
 * - Section 3 (Quiet Hours) uses the `advanced` prop and is collapsed by default
 * - Expanding the advanced section via toggle reveals its content
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { NotificationsSettings } from '../NotificationsSettings'
import enSettings from '../../../i18n/locales/en/settings.json'

// ─── Mocks ───────────────────────────────────────────────────────────────────

vi.mock('../NotificationTemplatesTab', () => ({
  NotificationTemplatesTab: () => (
    <div data-testid="notification-templates-tab">NotificationTemplatesTab</div>
  ),
}))

vi.mock('../EventsTab', () => ({
  EventsHooksTab: () => <div data-testid="events-hooks-tab">EventsHooksTab</div>,
}))

vi.mock('../NotificationHistoryTab', () => ({
  NotificationHistoryTab: () => <div data-testid="notification-history-tab">NotificationHistoryTab</div>,
}))

function lookupKey(ns: Record<string, unknown>, key: string): string | undefined {
  const parts = key.split('.')
  let v: unknown = ns
  for (const p of parts) {
    if (typeof v !== 'object' || v === null) return undefined
    v = (v as Record<string, unknown>)[p]
  }
  return typeof v === 'string' ? v : undefined
}

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: string | Record<string, unknown>) => {
      if (typeof opts === 'string') return opts
      if (opts !== undefined && typeof opts === 'object' && 'count' in opts)
        return `${key}:${String(opts.count)}`
      return lookupKey(enSettings, key) ?? key.split('.').pop() ?? key
    },
  }),
}))

const mockCreateQuietHoursMutate = vi.fn()
const mockUpdateQuietHoursMutate = vi.fn()
let mockQuietHoursConfigs: Array<{
  id: number
  name: string
  start_time: string
  end_time: string
  enabled: number
}> = []

vi.mock('@/hooks/useSystemApi', () => ({
  useQuietHours: () => ({ data: mockQuietHoursConfigs, isLoading: false }),
  useCreateQuietHours: () => ({ mutate: mockCreateQuietHoursMutate, isPending: false }),
  useUpdateQuietHours: () => ({ mutate: mockUpdateQuietHoursMutate, isPending: false }),
}))

vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

// ─── Test Helpers ─────────────────────────────────────────────────────────────

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
}

function renderPage() {
  return render(
    <BrowserRouter>
      <QueryClientProvider client={makeQueryClient()}>
        <NotificationsSettings />
      </QueryClientProvider>
    </BrowserRouter>,
  )
}

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('NotificationsSettings', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  // ── Layout ────────────────────────────────────────────────────────────────

  it('renders inside SettingsDetailLayout', () => {
    renderPage()
    expect(screen.getByTestId('settings-detail-layout')).toBeInTheDocument()
  })

  it('renders the page heading', () => {
    renderPage()
    expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument()
  })

  // ── Section presence ─────────────────────────────────────────────────────

  it('renders the Notification Channels section', () => {
    renderPage()
    expect(screen.getByTestId('section-notification-channels')).toBeInTheDocument()
  })

  it('renders the Events & Hooks section', () => {
    renderPage()
    expect(screen.getByTestId('section-events-hooks')).toBeInTheDocument()
  })

  it('renders the Quiet Hours section', () => {
    renderPage()
    expect(screen.getByTestId('section-quiet-hours')).toBeInTheDocument()
  })

  // ── All sections ──────────────────────────────────────────────────────────

  it('renders exactly 4 settings sections', () => {
    renderPage()
    const sections = screen.getAllByTestId('settings-section')
    expect(sections).toHaveLength(4)
  })

  // ── Section titles ────────────────────────────────────────────────────────

  it('shows "Notification Channels" section title', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-notification-channels')
    const title = wrapper.querySelector('[data-testid="settings-section-title"]')
    expect(title).toHaveTextContent('Notification Channels')
  })

  it('shows "Events & Hooks" section title', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-events-hooks')
    const title = wrapper.querySelector('[data-testid="settings-section-title"]')
    expect(title).toHaveTextContent('Events & Hooks')
  })

  it('shows "Quiet Hours" section title', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    const title = wrapper.querySelector('[data-testid="settings-section-title"]')
    expect(title).toHaveTextContent('Quiet Hours')
  })

  // ── Non-advanced sections do NOT have an advanced toggle ──────────────────

  it('Notification Channels section does not have an advanced toggle', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-notification-channels')
    expect(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]'),
    ).toBeNull()
  })

  it('Events & Hooks section does not have an advanced toggle', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-events-hooks')
    expect(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]'),
    ).toBeNull()
  })

  // ── Quiet Hours advanced section collapsed by default ─────────────────────

  it('Quiet Hours advanced content is collapsed by default', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    const toggle = wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]')
    expect(toggle).toBeInTheDocument()
    expect(wrapper.querySelector('[data-testid="settings-section-advanced-content"]')).toBeNull()
  })

  it('shows a summary description inside the Quiet Hours section', () => {
    renderPage()
    expect(screen.getByTestId('quiet-hours-summary')).toBeInTheDocument()
  })

  // ── Expanding advanced section ─────────────────────────────────────────────

  it('Quiet Hours expands and shows the config stub after clicking toggle', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    const toggle = wrapper.querySelector(
      '[data-testid="settings-section-advanced-toggle"]',
    ) as HTMLElement
    fireEvent.click(toggle)
    expect(
      wrapper.querySelector('[data-testid="settings-section-advanced-content"]'),
    ).toBeInTheDocument()
    expect(screen.getByTestId('quiet-hours-config-stub')).toBeInTheDocument()
  })
})

// ─── Step 23: notify_manual_actions toggle verification ──────────────────────

describe('NotificationsSettings — notify_manual_actions (Step 23)', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('NotificationTemplatesTab mock renders inside Channels section', () => {
    renderPage()
    expect(screen.getByTestId('notification-templates-tab')).toBeInTheDocument()
  })
})

// ─── Step 24: Quiet Hours UI stub ────────────────────────────────────────────

describe('NotificationsSettings — Quiet Hours stub (Step 24)', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('Quiet Hours advanced section renders the stub when expanded', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    const toggle = wrapper.querySelector(
      '[data-testid="settings-section-advanced-toggle"]'
    ) as HTMLElement
    fireEvent.click(toggle)
    expect(screen.getByTestId('quiet-hours-config-stub')).toBeInTheDocument()
  })

  it('renders the stub info banner', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    fireEvent.click(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]') as HTMLElement
    )
    expect(screen.getByTestId('quiet-hours-stub-banner')).toBeInTheDocument()
  })

  it('renders the three live quiet hours inputs after expanding', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    fireEvent.click(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]') as HTMLElement
    )
    expect(screen.getByTestId('quiet-hours-enabled-toggle')).toBeInTheDocument()
    expect(screen.getByTestId('quiet-hours-start-input')).toBeInTheDocument()
    expect(screen.getByTestId('quiet-hours-end-input')).toBeInTheDocument()
    // timezone input was removed — backend has no timezone column.
    expect(screen.queryByTestId('quiet-hours-timezone-input')).toBeNull()
  })

  it('start input falls back to default when no config exists', () => {
    mockQuietHoursConfigs = []
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    fireEvent.click(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]') as HTMLElement
    )
    expect(screen.getByTestId('quiet-hours-start-input')).toHaveValue('23:00')
  })

  it('save button creates a new quiet-hours config when none exists', async () => {
    mockQuietHoursConfigs = []
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    fireEvent.click(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]') as HTMLElement
    )
    fireEvent.click(screen.getByTestId('quiet-hours-save-btn'))
    await waitFor(() => {
      expect(mockCreateQuietHoursMutate).toHaveBeenCalled()
    })
    const [payload] = mockCreateQuietHoursMutate.mock.calls[0]
    expect(payload).toMatchObject({
      name: 'Quiet Hours',
      start_time: '23:00',
      end_time: '07:00',
      enabled: 0,
    })
  })

  it('save button updates the existing quiet-hours config when one exists', async () => {
    mockQuietHoursConfigs = [
      { id: 1, name: 'Quiet Hours', start_time: '22:00', end_time: '08:00', enabled: 1 },
    ]
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    fireEvent.click(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]') as HTMLElement
    )
    fireEvent.click(screen.getByTestId('quiet-hours-save-btn'))
    await waitFor(() => {
      expect(mockUpdateQuietHoursMutate).toHaveBeenCalled()
    })
    const [payload] = mockUpdateQuietHoursMutate.mock.calls[0]
    expect(payload).toMatchObject({
      id: 1,
      data: expect.objectContaining({ start_time: '22:00', end_time: '08:00', enabled: 1 }),
    })
  })

  it('toggle button flips enabled state and triggers a CRUD call', () => {
    mockQuietHoursConfigs = []
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    fireEvent.click(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]') as HTMLElement
    )
    const toggle = screen.getByTestId('quiet-hours-enabled-toggle')
    expect(toggle).toHaveAccessibleName('Enable Quiet Hours')
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    expect(mockCreateQuietHoursMutate).toHaveBeenCalled()
  })
})

// ─── Step 39: Quiet Hours section ────────────────────────────────────────────

describe('Quiet Hours section (Step 39)', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('renders heading "Quiet Hours"', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    const title = wrapper.querySelector('[data-testid="settings-section-title"]')
    expect(title).toHaveTextContent('Quiet Hours')
  })

  it('toggle-quiet-hours-enabled is rendered with unchecked toggle by default', () => {
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    fireEvent.click(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]') as HTMLElement
    )
    const toggleWrapper = screen.getByTestId('toggle-quiet-hours-enabled')
    expect(toggleWrapper).toBeInTheDocument()
    // The inner button should have aria-checked=false (enabled=false by default from mock)
    const innerBtn = toggleWrapper.querySelector('[data-testid="quiet-hours-enabled-toggle"]')
    expect(innerBtn).toHaveAttribute('aria-checked', 'false')
  })

  it('toggling calls the quiet-hours mutation (create when no config exists)', () => {
    mockQuietHoursConfigs = []
    renderPage()
    const wrapper = screen.getByTestId('section-quiet-hours')
    fireEvent.click(
      wrapper.querySelector('[data-testid="settings-section-advanced-toggle"]') as HTMLElement
    )
    const btn = screen.getByTestId('quiet-hours-enabled-toggle')
    fireEvent.click(btn)
    expect(mockCreateQuietHoursMutate).toHaveBeenCalled()
    const [payload] = mockCreateQuietHoursMutate.mock.calls[0]
    expect(payload).toMatchObject({ enabled: 1 })
  })
})
