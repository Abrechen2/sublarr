/**
 * Two Sonarr/Radarr instances can share an id (#69): every call that addresses a
 * series or movie passes the instance — and nothing extra when there is none.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'

const { get, post, put, patch, del } = vi.hoisted(() => ({
  get: vi.fn().mockResolvedValue({ data: {} }),
  post: vi.fn().mockResolvedValue({ data: {} }),
  put: vi.fn().mockResolvedValue({ data: {} }),
  patch: vi.fn().mockResolvedValue({ data: {} }),
  del: vi.fn().mockResolvedValue({ data: {} }),
}))

vi.mock('../core', () => ({ api: { get, post, put, patch, delete: del } }))
vi.mock('../client', () => ({ api: { get, post, put, patch, delete: del } }))

import {
  getLibrary,
  getSeriesDetail,
  getLibraryInstances,
  episodeSearch,
  episodeHistory,
  updateSeriesSettings as updateAbsoluteOrder,
  getSeriesFansubPrefs,
  setSeriesFansubPrefs,
  deleteSeriesFansubPrefs,
} from '../library'
import { assignProfile, bulkAssignProfile } from '../settings'
import {
  getSeriesSettings,
  updateSeriesSettings,
  patchSeriesTrackVariantOverride,
  patchMovieTrackVariantOverride,
  getResolvedSeriesSettings,
  getResolvedMovieSettings,
} from '../seriesSettings'
import { processSeries, updateSeriesProcessingConfig } from '../system/tools'

const INST = 'Sonarr 4K'

beforeEach(() => {
  for (const m of [get, post, put, patch, del]) m.mockClear()
})

describe('library list', () => {
  it('sends the selected instances', async () => {
    await getLibrary({ sonarrInstance: INST, radarrInstance: 'Radarr 4K' })
    expect(get).toHaveBeenLastCalledWith('/library', {
      params: { sonarr_instance: INST, radarr_instance: 'Radarr 4K' },
    })
  })

  it('sends no params for a single-instance install', async () => {
    await getLibrary()
    expect(get).toHaveBeenLastCalledWith('/library', { params: {} })
  })

  it('reads the instance list', async () => {
    await getLibraryInstances()
    expect(get).toHaveBeenLastCalledWith('/library/instances')
  })
})

describe('series calls carry the instance', () => {
  it('detail', async () => {
    await getSeriesDetail(7, INST)
    expect(get).toHaveBeenLastCalledWith('/library/series/7', { params: { instance: INST } })
    await getSeriesDetail(7)
    expect(get).toHaveBeenLastCalledWith('/library/series/7', { params: undefined })
  })

  it('episode search and history', async () => {
    await episodeSearch(5, undefined, INST)
    expect(post).toHaveBeenLastCalledWith('/episodes/5/search', undefined, {
      params: { instance: INST },
    })
    await episodeHistory(5, undefined, INST)
    expect(get).toHaveBeenLastCalledWith('/episodes/5/history', { params: { instance: INST } })
  })

  it('absolute order, overrides, fansub prefs and processing', async () => {
    await updateAbsoluteOrder(7, { absolute_order: true }, INST)
    expect(put).toHaveBeenLastCalledWith(
      '/library/series/7/settings',
      { absolute_order: true },
      { params: { instance: INST } },
    )
    await getSeriesSettings(7, INST)
    expect(get).toHaveBeenLastCalledWith('/series/7/settings', { params: { instance: INST } })
    await updateSeriesSettings(7, { min_attempts_per_day: 2 }, INST)
    expect(patch).toHaveBeenLastCalledWith(
      '/series/7/settings',
      { min_attempts_per_day: 2 },
      { params: { instance: INST } },
    )
    await getSeriesFansubPrefs(7, INST)
    expect(get).toHaveBeenLastCalledWith('/series/7/fansub-prefs', { params: { instance: INST } })
    await setSeriesFansubPrefs(7, { preferred_groups: [], excluded_groups: [], bonus: 1 }, INST)
    expect(put).toHaveBeenLastCalledWith(
      '/series/7/fansub-prefs',
      { preferred_groups: [], excluded_groups: [], bonus: 1 },
      { params: { instance: INST } },
    )
    await deleteSeriesFansubPrefs(7, INST)
    expect(del).toHaveBeenLastCalledWith('/series/7/fansub-prefs', { params: { instance: INST } })
    await processSeries(7, INST)
    expect(post).toHaveBeenLastCalledWith('/library/series/7/process', undefined, {
      params: { instance: INST },
    })
    await updateSeriesProcessingConfig(7, { hi_removal: true }, INST)
    expect(patch).toHaveBeenLastCalledWith(
      '/library/series/7/processing-config',
      { hi_removal: true },
      { params: { instance: INST } },
    )
  })

  it('track policy overrides, series and movie', async () => {
    await patchSeriesTrackVariantOverride(7, { cleanup_keep_sdh: true }, INST)
    expect(patch).toHaveBeenLastCalledWith(
      '/profiles-overrides/series/7',
      { cleanup_keep_sdh: true },
      { params: { instance: INST } },
    )
    await patchMovieTrackVariantOverride(3, { cleanup_keep_sdh: true }, 'Radarr 4K')
    expect(patch).toHaveBeenLastCalledWith(
      '/profiles-overrides/movie/3',
      { cleanup_keep_sdh: true },
      { params: { instance: 'Radarr 4K' } },
    )
    await getResolvedSeriesSettings(7, INST)
    expect(get).toHaveBeenLastCalledWith('/profiles-overrides/resolved/series/7', {
      params: { instance: INST },
    })
    await getResolvedMovieSettings(3)
    expect(get).toHaveBeenLastCalledWith('/profiles-overrides/resolved/movie/3', {
      params: undefined,
    })
  })
})

describe('profile assignment', () => {
  it('single assignment carries the instance in the body', async () => {
    await assignProfile('series', 7, 2, INST)
    expect(put).toHaveBeenLastCalledWith('/language-profiles/assign', {
      type: 'series',
      arr_id: 7,
      profile_id: 2,
      instance: INST,
    })
  })

  it('bulk assignment carries the instance in the body', async () => {
    await bulkAssignProfile('series', [7, 8], 2, INST)
    expect(put).toHaveBeenLastCalledWith('/language-profiles/assign-bulk', {
      type: 'series',
      arr_ids: [7, 8],
      profile_id: 2,
      instance: INST,
    })
  })

  it('leaves the body untouched without an instance', async () => {
    await assignProfile('movie', 3, 2)
    expect(put).toHaveBeenLastCalledWith('/language-profiles/assign', {
      type: 'movie',
      arr_id: 3,
      profile_id: 2,
    })
  })
})
