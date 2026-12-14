import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { RepairOverview } from '../RepairOverview'
import * as stats from '@/api/system/statistics'

vi.mock('@/api/system/statistics', () => ({ getActionStats: vi.fn() }))

const row = (action: string, group: string, count: number, failed = 0, legacy = false) => ({
  action,
  group,
  legacy,
  count,
  failed,
  triggers: {},
})

function renderIt() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <RepairOverview />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('RepairOverview', () => {
  beforeEach(() => vi.clearAllMocks())

  it('counts repair and cleanup actions only, names the most frequent and the failures', async () => {
    vi.mocked(stats.getActionStats).mockResolvedValue({
      range: '30d',
      total: 100,
      failed: 3,
      by_group: {},
      by_trigger: {},
      by_job: {},
      daily: { dates: [], groups: {} },
      by_action: [
        row('downloaded', 'download', 80),
        row('hi_removed', 'cleanup', 12, 2),
        row('repaired', 'repair', 5, 1),
        row('movie', 'repair', 40, 0, true),
      ],
    })
    renderIt()
    // repairs 5 − 1 = 4, cleanups 12 − 2 = 10, failed 3; downloads and legacy rows are not counted
    const tiles = await screen.findAllByText(/^(4|10|3)$/)
    expect(tiles.map((n) => n.textContent)).toEqual(['4', '10', '3'])
    expect(screen.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual([
      '/repair',
      '/statistics#repair-cleanup',
    ])
  })

  it('says so when nothing was repaired', async () => {
    vi.mocked(stats.getActionStats).mockResolvedValue({
      range: '30d',
      total: 0,
      failed: 0,
      by_group: {},
      by_trigger: {},
      by_job: {},
      daily: { dates: [], groups: {} },
      by_action: [],
    })
    renderIt()
    expect(await screen.findByText(/repair\.empty|nichts repariert|Nothing was repaired/)).toBeInTheDocument()
  })

  it('reports a failed load instead of zeros and retries on request', async () => {
    vi.mocked(stats.getActionStats).mockRejectedValueOnce(new Error('503'))
    renderIt()
    const err = await screen.findByTestId('health-repair-error')
    expect(screen.queryByText(/repair\.empty|nichts repariert|Nothing was repaired/)).toBeNull()
    vi.mocked(stats.getActionStats).mockResolvedValue({
      range: '30d', total: 0, failed: 0, by_group: {}, by_trigger: {}, by_job: {}, daily: { dates: [], groups: {} }, by_action: [],
    })
    fireEvent.click(err.querySelector('button') as HTMLElement)
    expect(await screen.findByText(/repair\.empty|nichts repariert|Nothing was repaired/)).toBeInTheDocument()
  })
})
