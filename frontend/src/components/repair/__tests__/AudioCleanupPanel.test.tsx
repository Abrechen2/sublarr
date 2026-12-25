import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AudioCleanupPanel } from '../AudioCleanupPanel'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown> | string) => {
      if (!o) return k
      if (typeof o === 'string') return o
      if ('defaultValue' in o) return String(o.defaultValue)
      return `${k}:${JSON.stringify(o)}`
    },
  }),
}))

const mockSave = vi.fn()
vi.mock('@/hooks/useApi', () => ({ useUpdateConfig: () => ({ mutate: mockSave }) }))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

const mockPreview = vi.fn()
const mockRun = vi.fn()
const mockStatus = vi.fn()
vi.mock('@/api/system/audioCleanup', () => ({
  previewAudioCleanup: (...a: unknown[]) => mockPreview(...a),
  runAudioCleanup: (...a: unknown[]) => mockRun(...a),
  getAudioCleanupStatus: () => mockStatus(),
  cancelAudioCleanup: vi.fn(),
}))

const idleStatus = {
  running: false, dry_run: true, total: 0, done: 0, remaining: 0,
  planned: { keep: 0, remove: 0 }, removed: 0, skipped: 0, failed: 0,
  recent: [], last_file: '', error: '', allow_remove: true, keep_languages: ['de', 'ja'],
}

function page(over: Record<string, unknown> = {}) {
  return {
    total_videos: 1, offset: 0, limit: 25, next_offset: null,
    counts: { keep: 1, remove: 1 }, allow_remove: true, keep_languages: ['de', 'ja'],
    videos: [{
      video: '/tv/Show/Show - S01E01.mkv', error: '', blocked: '',
      tracks: [
        { stream_index: 1, language: 'ja', raw_language: 'jpn', codec: 'aac', channels: 2, title: '', action: 'keep', reason: 'kept_language' },
        { stream_index: 2, language: 'fr', raw_language: 'fra', codec: 'ac3', channels: 6, title: '', action: 'remove', reason: 'language_not_kept' },
      ],
    }],
    ...over,
  }
}

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <AudioCleanupPanel />
    </QueryClientProvider>,
  )
}

describe('AudioCleanupPanel', () => {
  beforeEach(() => {
    mockPreview.mockReset()
    mockRun.mockReset()
    mockStatus.mockReset().mockResolvedValue(idleStatus)
  })

  it('lets the user change the keep list and saves it as the app-wide setting', async () => {
    renderPanel()
    const list = await screen.findByTestId('audio-keep-list')
    await within(list).findByText('ja')
    const box = within(list).getByRole('textbox')
    fireEvent.change(box, { target: { value: 'ar,' } })
    expect(mockSave).toHaveBeenCalledWith({ audio_cleanup_keep_languages: ['de', 'ja', 'ar'] }, expect.anything())
  })

  it('previews on demand and lists kept and removed tracks', async () => {
    mockPreview.mockResolvedValue(page())
    renderPanel()
    expect(mockPreview).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('repair.audio_cleanup.preview'))
    expect(await screen.findByText('Show - S01E01.mkv')).toBeTruthy()
    expect(screen.getByText('fr')).toBeTruthy()
    expect(mockPreview).toHaveBeenCalledWith({ scope: 'all' }, 0)
  })

  it('runs a dry run directly and a real run only after confirming', async () => {
    mockPreview.mockResolvedValue(page())
    mockRun.mockResolvedValue({ total: 1, remaining: 0 })
    renderPanel()
    fireEvent.click(screen.getByText('repair.audio_cleanup.preview'))
    await screen.findByText('Show - S01E01.mkv')

    fireEvent.click(screen.getByText('repair.audio_cleanup.dry_run'))
    await waitFor(() => expect(mockRun).toHaveBeenCalledTimes(1))
    expect(mockRun.mock.calls[0][1]).toMatchObject({ dry_run: true, resume: true, limit: 500 })

    fireEvent.click(screen.getByText('repair.audio_cleanup.run'))
    expect(await screen.findByText(/"remove":1,"videos":1/)).toBeTruthy()
    expect(mockRun).toHaveBeenCalledTimes(1)

    // The confirm button stays disabled until the checkbox is ticked.
    expect((screen.getByText('repair.audio_cleanup.confirm_button') as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByText('repair.audio_cleanup.confirm_button'))
    await waitFor(() => expect(mockRun).toHaveBeenCalledTimes(2))
    expect(mockRun.mock.calls[1][1]).toMatchObject({ dry_run: false })
  })

  it('keeps the real run disabled while removal is off in the settings', async () => {
    mockStatus.mockResolvedValue({ ...idleStatus, allow_remove: false })
    mockPreview.mockResolvedValue(page({ allow_remove: false }))
    renderPanel()
    fireEvent.click(screen.getByText('repair.audio_cleanup.preview'))
    await screen.findByText('Show - S01E01.mkv')
    expect((screen.getByText('repair.audio_cleanup.run') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('repair.audio_cleanup.remove_off_hint')).toBeTruthy()
  })

  it('shows the refusal on 409 remove_disabled', async () => {
    mockPreview.mockResolvedValue(page())
    mockRun.mockRejectedValue({ response: { status: 409, data: { code: 'remove_disabled' } } })
    renderPanel()
    fireEvent.click(screen.getByText('repair.audio_cleanup.preview'))
    await screen.findByText('Show - S01E01.mkv')
    fireEvent.click(screen.getByText('repair.audio_cleanup.run'))
    fireEvent.click(await screen.findByRole('checkbox'))
    fireEvent.click(await screen.findByText('repair.audio_cleanup.confirm_button'))
    expect(await screen.findByText('repair.audio_cleanup.refused')).toBeTruthy()
  })

  it('says how many videos are left after a run that stopped at its limit', async () => {
    mockStatus.mockResolvedValue({ ...idleStatus, dry_run: false, total: 500, done: 500, remaining: 77 })
    renderPanel()
    expect(await screen.findByText('repair.audio_cleanup.remaining:{"count":77}')).toBeTruthy()
  })

  it('shows the plan of a finished dry run', async () => {
    mockStatus.mockResolvedValue({
      ...idleStatus, total: 1, done: 1, planned: { keep: 1, remove: 1 },
      recent: [{ file: '/tv/Show/Show - S01E02.mkv', status: 'dry_run', detail: '', tracks: page().videos[0].tracks }],
    })
    renderPanel()
    expect(await screen.findByText('repair.audio_cleanup.dry_run_plan')).toBeTruthy()
    expect(screen.getByText('Show - S01E02.mkv')).toBeTruthy()
  })

  it('ignores a late video preview after switching to the whole library', async () => {
    let finish!: (data: ReturnType<typeof page>) => void
    mockPreview.mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
    renderPanel()
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'video' } })
    fireEvent.change(screen.getByPlaceholderText('repair.audio_cleanup.path'), { target: { value: '/tv/single.mkv' } })
    fireEvent.click(screen.getByText('repair.audio_cleanup.preview'))
    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(1))
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'all' } })
    await act(async () => finish(page()))
    expect(screen.queryByText('Show - S01E01.mkv')).toBeNull()
    expect(screen.getByText('repair.audio_cleanup.run')).toBeDisabled()
  })

  it('distinguishes preview counts from the whole-library run limit', async () => {
    mockPreview.mockResolvedValue(page({total_videos: 801, next_offset: 1}))
    renderPanel()
    fireEvent.click(screen.getByText('repair.audio_cleanup.preview'))
    await screen.findByText('Show - S01E01.mkv')
    fireEvent.click(screen.getByText('repair.audio_cleanup.run'))
    expect(await screen.findByText(/repair.audio_cleanup.confirm_batch/)).toHaveTextContent('"videos":500,"shown":1')
  })
})
