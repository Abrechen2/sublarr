import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { BrowserRouter } from 'react-router-dom'
import React from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { DashboardSidebar } from '../DashboardSidebar'

const healthyDetailed = {
  status: 'healthy',
  subsystems: {
    database: { healthy: true, backend: 'sqlite', size_bytes: 1048576, wal_mode: true },
    disk_media: { healthy: true, percent: 42, free_bytes: 107374182400 },
    arr_connectivity: {
      healthy: true,
      sonarr: [{ instance_name: 'Default', healthy: true, message: 'ok' }],
      radarr: [],
    },
  },
}
const detailedHealth = vi.hoisted(() => ({ data: undefined as unknown }))

const appConfig = vi.hoisted(() => ({ data: {} as Record<string, unknown> }))
const actionRows = vi.hoisted(() => ({ rows: [] as unknown[] }))

const runningTasks = vi.hoisted(() => ({ tasks: [] as unknown[] }))

const mockRefresh = vi.fn()
const mockBatch = vi.fn()

vi.mock('@/hooks/useRunningTasks', () => ({
  useRunningTasks: () => ({ data: { tasks: runningTasks.tasks } }),
}))
vi.mock('@/api/system/statistics', () => ({
  getActionStats: () => Promise.resolve({ by_action: actionRows.rows }),
}))
vi.mock('@/hooks/useApi', () => ({
  useConfig: () => ({ data: appConfig.data }),
  useProviders: () => ({
    data: {
      providers: [
        { name: 'OpenSubtitles', enabled: true, healthy: true, stats: { success_rate: 0.97 } },
        { name: 'AnimeTosho', enabled: true, healthy: false, stats: { success_rate: 0.45 } },
      ],
    },
    isLoading: false,
  }),
  useHealth: () => ({
    data: {
      services: { sonarr: 'connected', radarr: 'connected', ollama: 'ready' },
    },
    isLoading: false,
  }),
  useDetailedHealth: () => ({ data: detailedHealth.data, isLoading: false }),
  useCleanupStats: () => ({
    data: { total_files: 8200, duplicate_files: 12, potential_savings_bytes: 52428800 },
    isLoading: false,
  }),
  useRefreshWanted: () => ({ mutate: mockRefresh, isPending: false }),
  useStartWantedBatch: () => ({ mutate: mockBatch, isPending: false }),
  useWantedBatchStatus: () => ({ data: { is_running: false } }),
  useWantedSummary: () => ({ data: { scan_running: false } }),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock('@/lib/diskUtils', () => ({
  formatBytes: (bytes: number) => `${Math.round(bytes / 1024 / 1024)} MB`,
}))

function wrap(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <BrowserRouter>{ui}</BrowserRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  detailedHealth.data = healthyDetailed
  mockRefresh.mockClear()
  mockBatch.mockClear()
})

describe('DashboardSidebar', () => {
  it('renders the sidebar container', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('dashboard-sidebar')).toBeInTheDocument()
  })

  it('renders provider health panel', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('panel-providers')).toBeInTheDocument()
    expect(screen.getByText('OpenSubtitles')).toBeInTheDocument()
    expect(screen.getByText('AnimeTosho')).toBeInTheDocument()
  })

  it('renders green dot for healthy provider', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('provider-dot-OpenSubtitles')).toHaveAttribute('data-healthy', 'true')
  })

  it('renders red dot for unhealthy provider', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('provider-dot-AnimeTosho')).toHaveAttribute('data-healthy', 'false')
  })

  it('renders service status panel', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('panel-services')).toBeInTheDocument()
  })

  it('renders disk space panel with file count', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('panel-disk')).toBeInTheDocument()
    expect(screen.getByTestId('disk-total-files')).toBeInTheDocument()
  })

  it('renders quick actions panel with scan button', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('panel-actions')).toBeInTheDocument()
    expect(screen.getByTestId('btn-scan-library')).toBeInTheDocument()
  })

  it('calls refreshWanted when scan button is clicked', () => {
    wrap(<DashboardSidebar />)
    fireEvent.click(screen.getByTestId('btn-scan-library'))
    expect(mockRefresh).toHaveBeenCalledTimes(1)
  })

  it('renders wanted list link to /wanted', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('link-wanted')).toHaveAttribute('href', '/wanted')
  })

  it('has no separate "run automation" button: scanning is the scan button', () => {
    wrap(<DashboardSidebar />)
    expect(screen.queryByTestId('btn-run-now-sidebar')).toBeNull()
    expect(screen.getByTestId('btn-scan-library')).toBeInTheDocument()
  })

  it('renders logs link to /activity', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('link-logs')).toHaveAttribute('href', '/activity')
  })

  it('renders batch search button', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('btn-batch-search')).toBeInTheDocument()
  })

  it('renders system health panel with subsystem rows', () => {
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('panel-system-health')).toBeInTheDocument()
    expect(screen.getByTestId('health-dot-database')).toHaveAttribute('data-healthy', 'true')
    expect(screen.getByTestId('health-dot-disk_media')).toHaveAttribute('data-healthy', 'true')
    expect(screen.getByTestId('health-dot-sonarr-Default')).toHaveAttribute('data-healthy', 'true')
    expect(screen.queryByTestId('system-health-degraded')).not.toBeInTheDocument()
  })

  it('shows an unhealthy banner and the migration row when the schema is off head', () => {
    detailedHealth.data = {
      status: 'unhealthy',
      subsystems: {
        ...healthyDetailed.subsystems,
        database_migrations: {
          healthy: false,
          message: 'database migration failed: at old, expected new',
        },
      },
    }
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('system-health-unhealthy')).toHaveTextContent('sidebar.healthUnhealthy')
    expect(screen.queryByTestId('system-health-degraded')).not.toBeInTheDocument()
    expect(screen.getByTestId('health-dot-database_migrations')).toHaveAttribute(
      'data-healthy',
      'false',
    )
  })

  it('keeps the degraded banner for a degraded status', () => {
    detailedHealth.data = { ...healthyDetailed, status: 'degraded' }
    wrap(<DashboardSidebar />)
    expect(screen.getByTestId('system-health-degraded')).toBeInTheDocument()
    expect(screen.queryByTestId('system-health-unhealthy')).not.toBeInTheDocument()
  })

  describe('repair panel', () => {
    beforeEach(() => {
      appConfig.data = {}
      actionRows.rows = []
    })

    it('is hidden while no repair is switched on and nothing was repaired', () => {
      wrap(<DashboardSidebar />)
      expect(screen.queryByTestId('panel-repair')).toBeNull()
    })

    it('shows when a repair switch is on', () => {
      appConfig.data = { sign_cue_auto_clean: true }
      wrap(<DashboardSidebar />)
      expect(screen.getByTestId('panel-repair')).toBeTruthy()
    })

    it('shows when repairs happened, counting repaired and failed', async () => {
      actionRows.rows = [{ action: 'hi_removed', group: 'cleanup', legacy: false, count: 5, failed: 2, triggers: {} }]
      wrap(<DashboardSidebar />)
      const panel = await screen.findByTestId('panel-repair')
      expect(panel).toHaveTextContent('3')
      expect(panel).toHaveTextContent('2')
    })
  })

  describe('running panel', () => {
    beforeEach(() => {
      runningTasks.tasks = []
    })

    it('says so when nothing runs', () => {
      wrap(<DashboardSidebar />)
      expect(screen.getByTestId('panel-running')).toHaveTextContent('sidebar.runningIdle')
    })

    it('lists each running task with its progress and links repairs to the Repair page', () => {
      runningTasks.tasks = [
        { id: 'batch_translate', done: 3, total: 10, started_at: null, dry_run: false },
        { id: 'stream_sweep', done: null, total: null, started_at: null, dry_run: true },
      ]
      wrap(<DashboardSidebar />)
      expect(screen.getByTestId('running-batch_translate')).toHaveTextContent('3/10')
      expect(screen.getByTestId('running-stream_sweep')).toHaveAttribute('href', '/repair/stream-sweep')
    })
  })
})
