import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { StatisticsPage } from '../StatisticsPage'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown>) => (o && 'count' in o ? `${k}(${String(o.count)})` : k),
  }),
}))

vi.mock('@/components/statistics/ActionStatsSection', () => ({
  ActionStatsSection: ({ data }: { data?: { total: number } }) => <div data-testid="actions">{data?.total}</div>,
}))
vi.mock('@/components/statistics/RepairCleanupStats', () => ({
  RepairCleanupStats: ({ range }: { range: string }) => <div data-testid="repair-cleanup">{range}</div>,
}))
vi.mock('@/components/statistics/JobStatsSection', () => ({
  JobStatsSection: ({ jobs, actionsByJob }: { jobs?: unknown[]; actionsByJob: Record<string, number> }) => (
    <div data-testid="jobs">{jobs?.length}:{actionsByJob.wanted_search}</div>
  ),
}))

// recharts renders via ResponsiveContainer which needs layout; stub the primitives'
// charts to keep the test focused on page composition + data wiring.
vi.mock('@/components/statistics/primitives', () => ({
  StatTile: ({ label, value }: { label: string; value: unknown }) => (
    <div data-testid="tile">{label}:{String(value)}</div>
  ),
  BreakdownBars: () => <div data-testid="bars" />,
  TrendsChart: () => <div data-testid="trends" />,
}))

const subtitles = {
  total: 12, by_source: { provider: 10 }, by_language: { de: 8 }, by_provider: {}, avg_score: 77,
  sync_runs: 10, sync_ok: 6, sync_failed: 1, sync_skipped: 3, sync_rate: 0.857,
}
const translation = { total: 5, succeeded: 4, by_backend: { deepl: 5 }, total_chars: 100, total_cost_micro_usd: 2_000_000, avg_latency_ms: 400, pass_rate: 0.8, mt_awaiting_original: 3 }
const providers = { providers: [{ provider: 'opensubtitles', searches: 20, hit_rate: 0.5, downloads: 10, failures: 1, avg_score: 80, avg_response_ms: 100, auto_disabled: false }] }
const system = { cpu_percent: 12, memory_percent: 34, disk_percent: 56, uptime_seconds: 90000, db_size_bytes: 2_500_000, scheduler_runs: [] }
const library = { subtitle_files: 42, languages: ['de', 'en'], wanted_items: 7, wanted_open: 2 }
const actions = {
  range: '30d', total: 11, failed: 1, by_group: { translation: 4 }, by_trigger: {}, by_job: { wanted_search: 6 },
  daily: { dates: [], groups: {} },
  by_action: [
    { action: 'translated', group: 'translation', legacy: false, count: 3, failed: 1, triggers: {} },
    { action: 'retranslated', group: 'translation', legacy: false, count: 2, failed: 0, triggers: {} },
    { action: 'downloaded', group: 'download', legacy: false, count: 6, failed: 0, triggers: {} },
  ],
}
const jobs = { range: '30d', jobs: [{ job_id: 'wanted_search' }] }
const foreignTracks = {
  files_stripped: 9, tracks_removed: 21, bytes_freed_total: 2048, bytes_freed_30d: 1024,
  scan_counts: { pending: 0, clean: 1, affected: 0, stripped: 9, failed: 0 }, phase: 'idle', paused_reason: null,
}
const trends = { range: '30d', dates: ['2026-06-01'], downloads: [3], translations: [1], syncs: [0] }

vi.mock('@/hooks/useStatistics', () => ({
  useStatSubtitles: () => ({ data: subtitles, isLoading: false }),
  useStatTranslation: () => ({ data: translation, isLoading: false }),
  useStatProviders: () => ({ data: providers, isLoading: false }),
  useStatSystem: () => ({ data: system, isLoading: false }),
  useStatLibrary: () => ({ data: library, isLoading: false }),
  useStatTrends: () => ({ data: trends, isLoading: false }),
  useStatForeignTracks: () => ({ data: foreignTracks, isLoading: false }),
  useStatActions: () => ({ data: actions, isLoading: false }),
  useStatJobs: () => ({ data: jobs, isLoading: false }),
}))

describe('StatisticsPage', () => {
  it('renders KPI tiles, provider row and section titles from the data', () => {
    render(<MemoryRouter><StatisticsPage /></MemoryRouter>)
    expect(screen.getByText('title')).toBeInTheDocument()
    // overview tiles show the numbers
    expect(screen.getByText('overview.downloads_all_time:42')).toBeInTheDocument()
    expect(screen.getByText('overview.mt_awaiting:3')).toBeInTheDocument()
    // cost tile formats micro-usd -> $2.00
    expect(screen.getByText('translation.cost:$2.00')).toBeInTheDocument()
    // provider table renders the provider name
    expect(screen.getByText('opensubtitles')).toBeInTheDocument()
    // trends + breakdown charts mounted
    expect(screen.getByTestId('trends')).toBeInTheDocument()
    expect(screen.getAllByTestId('bars').length).toBeGreaterThan(0)
    // repair & cleanup: one section with the chosen range
    expect(screen.getByText('repair_cleanup.title')).toBeInTheDocument()
    expect(screen.getByTestId('repair-cleanup')).toHaveTextContent('30d')
  })

  it('labels the tiles by what they count', () => {
    render(<MemoryRouter><StatisticsPage /></MemoryRouter>)
    // translated subtitles = successful translated + retranslated actions, not backend calls
    expect(screen.getByText('overview.translations:4')).toBeInTheDocument()
    // open wanted items, not every wanted_items row
    expect(screen.getByText('overview.wanted_open:2')).toBeInTheDocument()
    // failed syncs from the backend; skipped runs are shown apart
    expect(screen.getByText('subtitles.sync_failed:1')).toBeInTheDocument()
    expect(screen.getByText('subtitles.sync_skipped:3')).toBeInTheDocument()
    expect(screen.getByText('translation.call_success_rate:80%')).toBeInTheDocument()
  })

  it('adds the action log and scheduler sections', () => {
    render(<MemoryRouter><StatisticsPage /></MemoryRouter>)
    expect(screen.getByText('actions.title')).toBeInTheDocument()
    expect(screen.getByTestId('actions')).toHaveTextContent('11')
    expect(screen.getByText('jobs.title')).toBeInTheDocument()
    expect(screen.getByTestId('jobs')).toHaveTextContent('1:6')
  })

  it('switches the active time range', () => {
    render(<MemoryRouter><StatisticsPage /></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: 'range.24h' }))
    // the range-bound sections now name the chosen range
    expect(screen.getAllByText('range.24h').length).toBeGreaterThan(1)
  })
})
