import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'

// ─── Mocks ───────────────────────────────────────────────────────────────────

const submit = vi.fn()
const getJob = vi.fn()
const getTracks = vi.fn()
const getPreference = vi.fn()
const getConfig = vi.fn()
const getRemote = vi.fn()
const mockDetectMutate = vi.fn()

vi.mock('@/hooks/useTranslationApi', () => ({
  useDetectOpeningEnding: () => ({ mutate: mockDetectMutate, isPending: false }),
  useBatchTranslate: () => ({ mutate: vi.fn(), isPending: false }),
}))

vi.mock('@/components/library/EpisodeRow', () => ({
  getRowStatus: () => 'ok',
}))

vi.mock('./EpisodeSearchPanel', () => ({
  EpisodeSearchPanel: () => null,
}))

vi.mock('./EpisodeHistoryPanel', () => ({
  EpisodeHistoryPanel: () => null,
}))

vi.mock('@/components/tracks/TrackPanel', () => ({
  TrackPanel: () => null,
}))

vi.mock('./EpisodeGrid', () => ({
  EPISODE_GRID_COLUMNS: '28px 50px 1fr 90px minmax(180px,1.5fr) 170px',
}))

vi.mock('./seriesUtils', () => ({
  deriveSubtitlePath: () => null,
  normLang: (code: string) => code,
}))

vi.mock('@/components/health/HealthBadge', () => ({
  HealthBadge: () => null,
}))

vi.mock('@/components/episodes/EpisodeActionMenu', () => ({
  EpisodeActionMenu: () => null,
}))

vi.mock('@/components/processing/SubtitleActionsMenu', () => ({
  SubtitleActionsMenu: () => null,
}))

vi.mock('@/api/client', () => ({
  listEpisodeTracks: (...args: unknown[]) => getTracks(...args),
  getSeriesAudioPref: (...args: unknown[]) => getPreference(...args),
  getWhisperConfig: () => getConfig(),
  getWhisperBackendConfig: () => getRemote(),
  getWhisperJob: (id: string) => getJob(id),
  submitWhisperJobWithTrack: (request: unknown) => submit(request),
  getSupportedLanguages: async () => [
    { code: 'en', name: 'English' }, { code: 'ja', name: 'Japanese' }, { code: 'ar', name: 'Arabic' },
  ],
  startWantedBatchSearch: vi.fn(),
  exportSubtitleNfo: vi.fn(),
  getSubtitleDownloadUrl: vi.fn(() => ''),
}))

vi.mock('@/components/shared/Toast', () => ({
  toast: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: 'en' },
  }),
}))

// ─── Test Data ────────────────────────────────────────────────────────────────

const baseEpisode = {
  id: 101,
  title: 'Test Episode',
  episode: 1,
  season: 1,
  has_file: true,
  file_path: '/media/show/s01e01.mkv',
  subtitles: {},
  subtitle_scores: {},
  subtitle_providers: {},
  wanted_status: null,
  wanted_id: null,
}

const baseProps = {
  season: 1,
  episodes: [baseEpisode],
  targetLanguages: ['de'],
  seriesId: 1,
  isExtracting: false,
  onExtract: vi.fn(),
  expandedEp: null,
  onSearch: vi.fn(),
  onInteractiveSearch: vi.fn(),
  onHistory: vi.fn(),
  onTracks: vi.fn(),
  onClose: vi.fn(),
  searchResults: null,
  searchLoading: false,
  historyEntries: [],
  historyLoading: false,
  onProcess: vi.fn(),
  onPreviewSub: vi.fn(),
  onEditSub: vi.fn(),
  onCompare: vi.fn(),
  onCombine: vi.fn(),
  onSync: vi.fn(),
  onSyncCompare: vi.fn(),
  onAutoSync: vi.fn(),
  onVideoSync: vi.fn(),
  onHealthCheck: vi.fn(),
  healthScores: {},
  onOpenEditor: vi.fn(),
  sidecarMap: {},
  onDeleteSidecar: vi.fn(),
  onOpenCleanupModal: vi.fn(),
  onPreview: vi.fn(),
  streamingEnabled: false,
  onRefreshSidecars: vi.fn(),
  t: (key: string) => key,
}

// ─── Tests ───────────────────────────────────────────────────────────────────

import { SeasonGroup } from '../SeasonGroup'

describe('SeasonGroup transcribe and detect buttons (Steps 62 & 63)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders transcribe button for episode with file', () => {
    render(<SeasonGroup {...baseProps} />)
    expect(screen.getByTestId('transcribe-btn-101')).toBeTruthy()
  })

  it('renders detect-oped button for episode with file', () => {
    render(<SeasonGroup {...baseProps} />)
    expect(screen.getByTestId('detect-oped-btn-101')).toBeTruthy()
  })

  it('calls detectOpEd.mutate with correct filePath on click', () => {
    render(<SeasonGroup {...baseProps} />)
    fireEvent.click(screen.getByTestId('detect-oped-btn-101'))
    expect(mockDetectMutate).toHaveBeenCalledWith('/media/show/s01e01.mkv')
  })

  it('does not render transcribe/detect buttons when episode has no file', () => {
    const noFileEpisode = { ...baseEpisode, has_file: false, file_path: '' }
    render(<SeasonGroup {...baseProps} episodes={[noFileEpisode]} />)
    expect(screen.queryByTestId('transcribe-btn-101')).toBeNull()
    expect(screen.queryByTestId('detect-oped-btn-101')).toBeNull()
  })
})

const open = () => fireEvent.click(screen.getByTestId('transcribe-btn-101'))
const button = () => screen.getByRole('button', { name: 'manual_whisper.start' })
const select = (name: string) => screen.getByRole('combobox', { name: 'manual_whisper.' + name })
const renderEpisode = () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<MemoryRouter><QueryClientProvider client={client}>
    <SeasonGroup {...baseProps} instance="two" />
  </QueryClientProvider></MemoryRouter>)
}

describe('Manual Whisper', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    HTMLDialogElement.prototype.showModal = function () { this.open = true }
    HTMLDialogElement.prototype.close = function () { this.open = false }
    getConfig.mockResolvedValue({ whisper_enabled: true, whisper_backend: 'faster_whisper' })
    getTracks.mockResolvedValue({ video_path: baseEpisode.file_path, tracks: [
      { index: 0, sub_index: 0, codec_type: 'subtitle', language: 'ja', codec: 'ass' },
      { index: 2, sub_index: 0, codec_type: 'audio', language: 'eng', codec: 'aac' },
      { index: 4, sub_index: 1, codec_type: 'audio', language: 'jpn', codec: 'flac' },
      { index: 5, sub_index: 2, codec_type: 'audio', language: 'und', codec: 'opus' },
    ] })
    getPreference.mockResolvedValue({ preferred_audio_track_index: 1 })
    submit.mockResolvedValue({ job_id: 'chosen' })
    getJob.mockResolvedValue({ status: 'failed', error: 'failed' })
  })

  it('opens lazily, uses the right instance and submits a relative audio index only after review', async () => {
    renderEpisode()
    expect(getTracks).not.toHaveBeenCalled()
    open()
    await screen.findByText('manual_whisper.start')
    expect(submit).not.toHaveBeenCalled()
    expect(getTracks).toHaveBeenCalledWith(101, 'two')
    expect(getPreference).toHaveBeenCalledWith(1, 'two')
    expect(select('track')).toHaveValue('1')
    expect(select('language')).toHaveValue('ja')
    fireEvent.change(select('language'), { target: { value: 'en' } })
    expect(button()).toBeDisabled()
    fireEvent.change(select('language'), { target: { value: 'ja' } })
    fireEvent.click(button())
    await waitFor(() => expect(submit).toHaveBeenCalledWith(expect.objectContaining({
      file_path: baseEpisode.file_path, language: 'ja', backend: 'faster_whisper', audio_track_index: 1,
    })))
    expect(await screen.findByRole('alert')).toHaveTextContent('manual_whisper.failed')
    expect(screen.queryByText('manual_whisper.download')).not.toBeInTheDocument()
  })

  it('requires an explicit language for untagged audio and consent before sending it to Subgen', async () => {
    getConfig.mockResolvedValue({ whisper_enabled: true, whisper_backend: 'subgen' })
    getRemote.mockResolvedValue({ endpoint: 'https://speech.example.test/private' })
    renderEpisode()
    open()
    await screen.findByText('manual_whisper.start')
    fireEvent.change(select('track'), { target: { value: '2' } })
    expect(select('language')).toHaveValue('')
    expect(button()).toBeDisabled()
    fireEvent.change(select('language'), { target: { value: 'ar' } })
    expect(button()).toBeDisabled()
    fireEvent.click(screen.getByRole('checkbox', { name: 'manual_whisper.consent' }))
    fireEvent.click(button())
    await waitFor(() => expect(submit).toHaveBeenCalledWith({
      file_path: baseEpisode.file_path, language: 'ar', backend: 'subgen',
      audio_track_index: 2, confirm_language: true,
    }))
  })

  it('resumes progress on reopen and downloads Unicode SRT only on request', async () => {
    getJob.mockResolvedValueOnce({ status: 'transcribing', progress: 0.4 }).mockResolvedValue({
      status: 'completed', srt_content: '1\n00:00:00,000 --> 00:00:01,000\n日本語', language: 'ja',
    })
    const create = vi.fn(() => 'blob:transcript')
    URL.createObjectURL = create
    URL.revokeObjectURL = vi.fn()
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    try {
      renderEpisode()
      open()
      await screen.findByText('manual_whisper.start')
      fireEvent.click(button())
      await screen.findByText('manual_whisper.transcribing')
      expect(screen.getByRole('progressbar')).toHaveAttribute('value', '40')
      fireEvent.click(screen.getByRole('button', { name: 'manual_whisper.close' }))
      open()
      const download = await screen.findByText('manual_whisper.download')
      expect(create).not.toHaveBeenCalled()
      fireEvent.click(download)
      expect(create).toHaveBeenCalledWith(expect.any(Blob))
      expect(click.mock.instances[0]).toHaveAttribute('download', 's01e01.ja.srt')
      expect(submit).toHaveBeenCalledTimes(1)
      expect(getJob).toHaveBeenCalledWith('chosen')
    } finally { click.mockRestore() }
  })

  it('offers settings instead of submitting when disabled', async () => {
    getConfig.mockResolvedValue({ whisper_enabled: false })
    renderEpisode()
    open()
    expect(await screen.findByText('manual_whisper.settings')).toHaveAttribute('href', '/settings/providers/transcription')
    expect(submit).not.toHaveBeenCalled()
  })

  it('does not send audio after the remote destination changes', async () => {
    getConfig.mockResolvedValue({ whisper_enabled: true, whisper_backend: 'subgen' })
    getRemote.mockResolvedValueOnce({ endpoint: 'https://one.example.test' }).mockResolvedValue({ endpoint: 'https://two.example.test' })
    renderEpisode()
    open()
    await screen.findByText('manual_whisper.start')
    fireEvent.click(screen.getByRole('checkbox', { name: 'manual_whisper.consent' }))
    fireEvent.click(button())
    expect(await screen.findByRole('alert')).toHaveTextContent('manual_whisper.changed')
    expect(submit).not.toHaveBeenCalled()
  })
})
