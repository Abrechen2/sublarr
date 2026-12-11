import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'

// ─── Mocks ────────────────────────────────────────────────────────────────────

let mockTranslationEnabled = false

vi.mock('@/hooks/useApi', () => ({
  useTranslationEnabled: () => mockTranslationEnabled,
  useWantedItems: () => ({
    data: {
      data: [
        {
          id: 1,
          title: 'Frieren S02E03',
          season_episode: 'S02E03',
          status: 'failed',
          current_score: 0,
          last_search_at: '2026-03-19T10:00:00Z',
          file_path: '/media/frieren.mkv',
          item_type: 'episode',
        },
        {
          id: 2,
          title: 'Solo Leveling S01E12',
          season_episode: 'S01E12',
          status: 'found',
          current_score: 35,
          last_search_at: '2026-03-18T08:00:00Z',
          file_path: '/media/solo.mkv',
          item_type: 'episode',
        },
        {
          id: 3,
          title: 'Normal Item',
          season_episode: '',
          status: 'wanted',
          current_score: 200,
          last_search_at: null,
          file_path: '/media/normal.mkv',
          item_type: 'movie',
        },
      ],
      total: 3,
      page: 1,
      per_page: 100,
    },
    isLoading: false,
  }),
  useJobs: () => ({
    data: { data: [], total: 0, page: 1, total_pages: 1 },
    isLoading: false,
  }),
  useSearchWantedItem: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateWantedStatus: () => ({ mutate: vi.fn(), isPending: false }),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string) => fallback ?? key,
    i18n: { language: 'en', changeLanguage: vi.fn() },
  }),
}))

// Mock the sub-pages to avoid pulling in their full dependency trees
vi.mock('@/components/activity/NowTab', () => ({
  NowTab: () => <div data-testid="now-tab-content">Now Content</div>,
}))

vi.mock('@/components/activity/ScheduledTab', () => ({
  ScheduledTab: () => <div data-testid="scheduled-tab-content">Scheduled Content</div>,
}))

vi.mock('@/components/activity/UnifiedHistoryTab', () => ({
  UnifiedHistoryTab: () => <div data-testid="history-page-content">History Content</div>,
}))

vi.mock('@/pages/Blacklist', () => ({
  BlacklistPage: () => <div data-testid="blacklist-page-content">Blacklist Content</div>,
}))

let mockRunning: Array<{ id: string }> = []
vi.mock('@/hooks/useRunningTasks', () => ({
  useRunningTasks: () => ({ data: { tasks: mockRunning } }),
}))

vi.mock('@/components/layout/PageHeader', () => ({
  PageHeader: ({ title, subtitle }: { title: string; subtitle?: string }) => (
    <div data-testid="page-header">
      <h1>{title}</h1>
      {subtitle && <p>{subtitle}</p>}
    </div>
  ),
}))

vi.mock('@/components/shared/PillTabs', () => ({
  PillTabs: ({
    tabs,
    activeTab,
    onChange,
  }: {
    tabs: Array<{ id: string; label: string; count?: number }>
    activeTab: string
    onChange: (id: string) => void
  }) => (
    <div data-testid="pill-tabs">
      {tabs.map((tab) => (
        <button
          key={tab.id}
          data-testid={`tab-${tab.id}`}
          data-active={activeTab === tab.id}
          onClick={() => onChange(tab.id)}
        >
          {tab.label}
          {tab.count !== undefined && <span data-testid={`tab-count-${tab.id}`}>{tab.count}</span>}
        </button>
      ))}
    </div>
  ),
}))

// ─── Helpers ──────────────────────────────────────────────────────────────────

function createQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
}

function renderWithProviders(initialEntry = '/activity') {
  const queryClient = createQueryClient()
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <React.Suspense fallback={<div>Loading...</div>}>
          {/* Import inline to pick up mocks */}
          <ActivityPageWrapper />
        </React.Suspense>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

// We need to import after mocks are set up
import { ActivityPage } from '@/pages/ActivityPage'

function ActivityPageWrapper() {
  return <ActivityPage />
}

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('ActivityPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockTranslationEnabled = false
    mockRunning = []
  })

  it('renders the page with header and tabs', () => {
    renderWithProviders()

    expect(screen.getByTestId('activity-page')).toBeInTheDocument()
    expect(screen.getByTestId('page-header')).toBeInTheDocument()
    expect(screen.getByTestId('pill-tabs')).toBeInTheDocument()
  })

  it('shows Now, Scheduled, History and Blacklist, in that order', () => {
    renderWithProviders()

    const ids = screen.getAllByRole('button').map((b) => b.getAttribute('data-testid'))
    expect(ids).toEqual(['tab-now', 'tab-scheduled', 'tab-history', 'tab-blacklist'])
  })

  it('has no Queue or Translations tab, also with translation enabled', () => {
    mockTranslationEnabled = true
    renderWithProviders()

    expect(screen.queryByTestId('tab-queue')).not.toBeInTheDocument()
    expect(screen.queryByTestId('tab-translations')).not.toBeInTheDocument()
  })

  it('defaults to the Now tab', () => {
    renderWithProviders('/activity')

    expect(screen.getByTestId('tab-now')).toHaveAttribute('data-active', 'true')
    expect(screen.getByTestId('now-tab-content')).toBeInTheDocument()
  })

  it.each(['queue', 'translations'])('old link ?tab=%s opens the Now tab', (old) => {
    renderWithProviders(`/activity?tab=${old}`)

    expect(screen.getByTestId('tab-now')).toHaveAttribute('data-active', 'true')
    expect(screen.getByTestId('now-tab-content')).toBeInTheDocument()
  })

  it('renders the Scheduled tab', () => {
    renderWithProviders('/activity?tab=scheduled')

    expect(screen.getByTestId('scheduled-tab-content')).toBeInTheDocument()
    expect(screen.queryByTestId('now-tab-content')).not.toBeInTheDocument()
  })

  it('renders history tab content when tab=history', () => {
    renderWithProviders('/activity?tab=history')

    expect(screen.getByTestId('history-page-content')).toBeInTheDocument()
  })

  it('renders blacklist tab content when tab=blacklist', () => {
    renderWithProviders('/activity?tab=blacklist')

    expect(screen.getByTestId('blacklist-page-content')).toBeInTheDocument()
  })

  it('switches tabs when clicking a tab button', () => {
    renderWithProviders('/activity?tab=now')

    fireEvent.click(screen.getByTestId('tab-scheduled'))

    expect(screen.getByTestId('scheduled-tab-content')).toBeInTheDocument()
    expect(screen.queryByTestId('now-tab-content')).not.toBeInTheDocument()
  })

  it('counts running tasks on the Now tab', () => {
    mockRunning = [{ id: 'stream_sweep' }, { id: 'wanted_search' }]
    renderWithProviders()

    expect(screen.getByTestId('tab-count-now')).toHaveTextContent('2')
  })

  it('falls back to the Now tab for an invalid tab param', () => {
    renderWithProviders('/activity?tab=invalid')

    expect(screen.getByTestId('tab-now')).toHaveAttribute('data-active', 'true')
  })
})
