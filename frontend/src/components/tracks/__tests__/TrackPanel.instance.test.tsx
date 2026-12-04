import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'

// Two Sonarr instances share episode ids (#69): the panel names its instance in every call.

const mocks = vi.hoisted(() => ({
  listTracks: vi.fn(),
  listSubs: vi.fn(),
  extract: vi.fn(),
  cached: vi.fn(),
}))

vi.mock('@/api/client', () => ({
  listEpisodeTracks: mocks.listTracks,
  extractTrack: mocks.extract,
  convertSubtitle: vi.fn(),
  removeTrackFromContainer: vi.fn(),
  getRemuxJob: vi.fn(),
  restoreRemuxBackup: vi.fn(),
  detectDubtitle: vi.fn(),
  getCachedDubtitle: mocks.cached,
  listEpisodeSubtitles: mocks.listSubs,
  deleteSubtitles: vi.fn(),
  getSubtitleDownloadUrl: (p: string) => `/dl?path=${p}`,
  setTrackDefault: vi.fn(),
  autoSyncFile: vi.fn(),
}))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

import { TrackPanel } from '../TrackPanel'

describe('TrackPanel with an instance', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.listTracks.mockResolvedValue({
      video_path: '/media/show/s01e01.mkv',
      tracks: [
        { index: 2, codec: 'ass', codec_type: 'subtitle', language: 'de', title: 'German', default: false, forced: false },
      ],
    })
    mocks.listSubs.mockResolvedValue({ subtitles: [], video_path: '/media/show/s01e01.mkv' })
    mocks.cached.mockResolvedValue(null)
    mocks.extract.mockResolvedValue({ output_path: '/media/show/s01e01.de.ass' })
  })

  it('lists tracks and sidecars of its instance', async () => {
    render(<TrackPanel episodeId={1} instance="Sonarr 4K" onOpenEditor={vi.fn()} />)
    await screen.findByTestId('remux-remove-track-2')
    expect(mocks.listTracks).toHaveBeenCalledWith(1, 'Sonarr 4K')
    expect(mocks.listSubs).toHaveBeenCalledWith(1, 'Sonarr 4K')
    expect(mocks.cached).toHaveBeenCalledWith(1, 'Sonarr 4K')
  })

  it('extracts a track from the file of its instance', async () => {
    render(<TrackPanel episodeId={1} instance="Sonarr 4K" onOpenEditor={vi.fn()} />)
    await screen.findByTestId('remux-remove-track-2')
    fireEvent.click(screen.getByTitle('Extract as sidecar file'))
    await waitFor(() => expect(mocks.extract).toHaveBeenCalledWith(1, 2, undefined, 'Sonarr 4K'))
  })
})
