import { MemoryRouter } from 'react-router-dom'
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'

// ─── Mocks ───────────────────────────────────────────────────────────────────

vi.mock('@/hooks/useTranslationApi', () => ({
  useDetectOpeningEnding: () => ({ mutate: vi.fn(), isPending: false }),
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
  t: (key: string, options?: { path?: string }) => (options?.path ? `${key} ${options.path}` : key),
}

// ─── Tests ───────────────────────────────────────────────────────────────────

import { SeasonGroup } from '../SeasonGroup'
import type { SidecarSubtitle } from '@/types/library'

const file = (suffix: string, format: string, modifier?: SidecarSubtitle['modifier']): SidecarSubtitle => ({
  path: `/media/show/s01e01.${suffix}`, language: 'de', format, modifier, size_bytes: 1, modified_at: 0,
})
const files = [
  file('de.ass', 'ass'),
  file('de.srt', 'srt'),
  file('de.hi.srt', 'srt', 'hi'),
  file('de.sdh.srt', 'srt', 'sdh'),
  file('de.forced.srt', 'srt', 'forced'),
]

/** Bulk delete takes every file of a language and format, so each one must be visible. */
describe('SeasonGroup lists every file of a target language', () => {
  it.each(['ass', 'srt', 'embedded_ass', ''])('when the active track is "%s"', (active) => {
    const onDeleteSidecar = vi.fn()
    render(
      <MemoryRouter>
        <SeasonGroup
          {...baseProps}
          episodes={[{ ...baseEpisode, subtitles: { de: active } }]}
          sidecarMap={{ '101': files }}
          onDeleteSidecar={onDeleteSidecar}
        />
      </MemoryRouter>,
    )
    for (const { path } of files) {
      fireEvent.click(screen.getByTitle(`episode_ui.delete_path ${path}`))
      expect(onDeleteSidecar).toHaveBeenLastCalledWith(path)
    }
  })
})
