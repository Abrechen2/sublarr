import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { RepairCleanupStats } from '../RepairCleanupStats'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown>) => (o && 'count' in o ? `${k}(${String(o.count)})` : k),
  }),
}))
vi.mock('@/components/statistics/ForeignTrackCleanupCard', () => ({
  ForeignTrackCleanupCard: () => <div data-testid="since-start" />,
}))
const mockActions = vi.fn()
const mockScan = vi.fn()
vi.mock('@/api/system/statistics', () => ({ getActionStats: (r: string) => mockActions(r) }))
vi.mock('@/api/system/repair', () => ({ getDuplicateDialogue: () => mockScan() }))

const row = (action: string, group: string, count: number, failed = 0, legacy = false) => ({
  action, group, legacy, count, failed, triggers: {},
})
const member = (n: number, flagged = false) => ({
  sidecar: `/tv/S/S - E${n}.de.srt`, video: `/tv/S/S - E${n}.mkv`, episode: `E${n}`,
  provenance: 'unknown', release: '', flagged, likely_owner: false, embedded_lift: null, modified_at: 1, size_bytes: 1,
})
const group = (over: Record<string, unknown>) => ({
  series: 'S', language: 'de', format: 'srt', dialogue_lines: 60, undecided: false, members: [member(1), member(2, true)], ...over,
})

function renderIt(range: '30d' | '7d' = '30d') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <RepairCleanupStats range={range} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
const tile = (label: string) => screen.getByText(label).parentElement as HTMLElement

describe('RepairCleanupStats', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockActions.mockResolvedValue({
      range: '30d', total: 0, failed: 0, by_group: {}, by_trigger: {}, by_job: {}, daily: { dates: [], groups: {} },
      by_action: [
        row('repaired', 'repair', 5, 1),
        row('requeued', 'cleanup', 6),
        row('downloaded', 'download', 80),
        row('old', 'repair', 40, 0, true),
      ],
    })
    mockScan.mockResolvedValue({ scanned: true, finished_at: '2026-12-14T10:00:00Z', count: 0, groups: [] })
  })

  it('counts repairs, cleanup actions and failures apart, and never mixes in downloads or legacy rows', async () => {
    renderIt()
    await waitFor(() => expect(within(tile('repair_cleanup.repaired')).getByText('4')).toBeInTheDocument())
    expect(within(tile('repair_cleanup.cleaned')).getByText('6')).toBeInTheDocument()
    expect(within(tile('repair_cleanup.failed')).getByText('1')).toBeInTheDocument()
    expect(screen.getByText('repair_cleanup.definition')).toBeInTheDocument()
  })

  it('names the chosen range for the period and keeps totals and snapshot apart', async () => {
    renderIt('7d')
    await screen.findByText('repair_cleanup.repaired')
    expect(mockActions).toHaveBeenCalledWith('7d')
    expect(screen.getByText('repair_cleanup.since_start')).toBeInTheDocument()
    expect(screen.getByTestId('since-start')).toBeInTheDocument()
    expect(screen.getByText('repair_cleanup.snapshot')).toBeInTheDocument()
  })

  it('splits the last scan into suggested, manual and locked groups that add up', async () => {
    const groups = [
      ...Array.from({ length: 26 }, () => group({})),
      ...Array.from({ length: 106 }, () => group({ undecided: true })),
      ...Array.from({ length: 22 }, () => group({ undecided: true, duplicate_video: true })),
      ...Array.from({ length: 2 }, () => group({ ambiguous: true })),
    ]
    mockScan.mockResolvedValue({ scanned: true, finished_at: '2026-12-14T10:00:00Z', count: 156, groups })
    renderIt()
    await screen.findByText('repair_cleanup.groups_total')
    expect(within(tile('repair_cleanup.groups_total')).getByText('156')).toBeInTheDocument()
    expect(within(tile('repair_cleanup.groups_suggested')).getByText('26')).toBeInTheDocument()
    expect(within(tile('repair_cleanup.groups_manual')).getByText('106')).toBeInTheDocument()
    expect(within(tile('repair_cleanup.groups_locked')).getByText('24')).toBeInTheDocument()
  })

  it('invents nothing for a library that was never scanned', async () => {
    mockScan.mockResolvedValue({ scanned: false, finished_at: null, count: 0, groups: [] })
    renderIt()
    expect(await screen.findByText('repair_cleanup.snapshot_none')).toBeInTheDocument()
    expect(screen.queryByText('repair_cleanup.groups_total')).toBeNull()
  })

  it('says a failed load apart from "nothing repaired" and offers a retry, per block', async () => {
    mockActions.mockRejectedValueOnce(new Error('503'))
    mockScan.mockRejectedValueOnce(new Error('503'))
    renderIt()
    expect(await screen.findByTestId('repair-period-error')).toBeInTheDocument()
    expect(await screen.findByTestId('repair-snapshot-error')).toBeInTheDocument()
    expect(screen.queryByText('repair_cleanup.empty(30d)')).toBeNull()
    expect(screen.queryByText('repair_cleanup.snapshot_none')).toBeNull()
    expect(screen.queryByText('repair_cleanup.repaired')).toBeNull()
    fireEvent.click(within(screen.getByTestId('repair-period-error')).getByRole('button'))
    expect(await screen.findByText('repair_cleanup.repaired')).toBeInTheDocument()
  })

  it('keeps the other blocks working when one fails', async () => {
    mockScan.mockRejectedValue(new Error('503'))
    renderIt()
    expect(await screen.findByTestId('repair-snapshot-error')).toBeInTheDocument()
    await waitFor(() => expect(within(tile('repair_cleanup.repaired')).getByText('4')).toBeInTheDocument())
    expect(screen.getByTestId('since-start')).toBeInTheDocument()
  })

  it('shows a loaded but empty result as empty, not as an error', async () => {
    mockActions.mockResolvedValue({
      range: '30d', total: 0, failed: 0, by_group: {}, by_trigger: {}, by_job: {}, daily: { dates: [], groups: {} }, by_action: [],
    })
    renderIt()
    expect(await screen.findByText(/repair_cleanup\.empty/)).toBeInTheDocument()
    expect(screen.queryByTestId('repair-period-error')).toBeNull()
  })
})
