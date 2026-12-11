import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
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
    // 12 − 2 + 5 − 1 = 14 repaired, 3 failed; downloads and legacy rows are not counted
    const tiles = await screen.findAllByText(/^(14|3)$/)
    expect(tiles.map((n) => n.textContent)).toEqual(['14', '3'])
    expect(screen.getByRole('link')).toHaveAttribute('href', '/repair')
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
})
