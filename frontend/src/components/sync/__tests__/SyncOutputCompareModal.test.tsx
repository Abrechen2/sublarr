import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { SyncOutputCompareModal } from '../SyncOutputCompareModal'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string, opts?: Record<string, unknown>) => (opts ? `${key}:${JSON.stringify(opts)}` : key) }),
}))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

const compareMock = vi.fn()
const startMock = vi.fn()
const statusMock = vi.fn()
const tracksMock = vi.fn()
const appliedMock = vi.fn()
vi.mock('@/api/client', () => ({
  listEpisodeTracks: (...a: unknown[]) => tracksMock(...a),
  getSyncJobStatus: (...a: unknown[]) => statusMock(...a),
  syncCompare: (...a: unknown[]) => compareMock(...a),
  startVideoSync: (...a: unknown[]) => startMock(...a),
}))

function renderModal(episodeId?: number) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <SyncOutputCompareModal
        subtitlePath="/m/ep.en.srt"
        videoPath="/m/ep.mkv"
        onClose={vi.fn()}
        episodeId={episodeId}
        instance="two"
        onApplied={appliedMock}
      />
    </QueryClientProvider>,
  )
}

describe('SyncOutputCompareModal', () => {
  beforeEach(() => vi.clearAllMocks())

  it('renders candidate cues and applies the chosen engine', async () => {
    compareMock.mockResolvedValue({
      original: [{ start: 1000, end: 3000, text: 'Hello' }],
      candidates: [{ engine: 'ffsubsync', status: 'ok', preview_id: 'chosen', shift_ms: 500, cues: [{ start: 1500, end: 3500, text: 'Hello' }] }],
      any_output: true,
    })
    startMock.mockResolvedValue({ job_id: 'j1' })
    statusMock.mockResolvedValue({ status: 'completed' })
    renderModal()

    await waitFor(() => expect(screen.getByText(/sync_compare.apply/)).toBeInTheDocument())
    fireEvent.click(screen.getByText(/sync_compare.apply/))

    await waitFor(() => expect(startMock).toHaveBeenCalledTimes(1))
    expect(startMock).toHaveBeenCalledWith(
      expect.objectContaining({ file_path: '/m/ep.en.srt', video_path: '/m/ep.mkv', engine: 'ffsubsync', preview_id: 'chosen' }),
    )
  })

  it('shows the no-output failure surface when no engine produced output', async () => {
    compareMock.mockResolvedValue({
      original: [{ start: 1000, end: 3000, text: 'Hello' }],
      candidates: [{ engine: 'ffsubsync', status: 'unavailable', error: 'not installed' }],
      any_output: false,
    })
    renderModal()

    await waitFor(() => expect(screen.getByText(/sync_compare.no_output/)).toBeInTheDocument())
    // No apply button when there is no ok candidate.
    expect(screen.queryByText(/sync_compare.apply:/)).not.toBeInTheDocument()
  })
})

it('previews and applies the same embedded reference from the current instance', async () => {
  vi.clearAllMocks()
  tracksMock.mockResolvedValue({ video_path: '/m/ep.mkv', tracks: [
    { index: 4, codec_type: 'subtitle', codec: 'ass', language: 'ja' },
    { index: 5, codec_type: 'subtitle', codec: 'hdmv_pgs_subtitle', language: 'en' },
  ] })
  compareMock.mockImplementation(async ({ reference_track_index }) => ({
    original: [],
    candidates: reference_track_index === 4 ? [{ engine: 'alass', status: 'ok', preview_id: 'chosen', cues: [] }] : [],
    any_output: reference_track_index === 4,
  }))
  startMock.mockResolvedValue({ job_id: 'job' })
  statusMock.mockResolvedValue({ status: 'failed', error: 'rejected' })
  renderModal(9)
  const select = await screen.findByRole('combobox')
  expect(tracksMock).toHaveBeenCalledWith(9, 'two')
  expect(screen.queryByText(/PGS/i)).not.toBeInTheDocument()
  fireEvent.change(select, { target: { value: '4' } })
  fireEvent.click(await screen.findByText(/sync_compare.apply:/))
  await waitFor(() => expect(startMock).toHaveBeenCalledWith(expect.objectContaining({ engine: 'alass', reference_track_index: 4, preview_id: 'chosen' })))
  await waitFor(() => expect(statusMock).toHaveBeenCalledWith('job'))
  expect(appliedMock).not.toHaveBeenCalled()
})
