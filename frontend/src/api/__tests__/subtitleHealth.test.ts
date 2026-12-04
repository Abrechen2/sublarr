/** The health scans name the Sonarr instance their ids belong to (#69). */
import { describe, it, expect, vi } from 'vitest'

const { post } = vi.hoisted(() => ({ post: vi.fn().mockResolvedValue({ data: {} }) }))

vi.mock('../core', () => ({ api: { post } }))

import { scanSeriesHealth, scanEpisodeHealth, fixHealthIssue } from '../subtitleHealth'

describe('subtitle health instance', () => {
  it('series scan names the instance', async () => {
    await scanSeriesHealth(12, 'Sonarr 4K')
    expect(post).toHaveBeenLastCalledWith('/library/series/12/health/scan', undefined, {
      params: { instance: 'Sonarr 4K' },
    })
  })

  it('names none for the default instance', async () => {
    await scanSeriesHealth(12)
    expect(post).toHaveBeenLastCalledWith('/library/series/12/health/scan', undefined, {
      params: undefined,
    })
  })

  it('episode scan and fix name the instance', async () => {
    await scanEpisodeHealth(5, 'B')
    expect(post).toHaveBeenLastCalledWith('/library/episodes/5/health/scan', undefined, {
      params: { instance: 'B' },
    })
    await fixHealthIssue(5, 1, 'repair', undefined, 'B')
    expect(post).toHaveBeenLastCalledWith(
      '/library/episodes/5/health/fix',
      { finding_id: 1, action: 'repair', opts: undefined },
      { params: { instance: 'B' } },
    )
  })
})
