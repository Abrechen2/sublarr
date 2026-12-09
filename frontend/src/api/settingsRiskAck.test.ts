import { describe, it, expect, vi } from 'vitest'
import { rememberAck } from '@/lib/riskAck'

const put = vi.hoisted(() => vi.fn().mockResolvedValue({ data: {} }))
vi.mock('./core', () => ({ api: { put, get: vi.fn(), post: vi.fn() } }))

describe('updateConfig risk acknowledgement', () => {
  it('sends acknowledge_risk only for a key the danger dialog confirmed', async () => {
    const { updateConfig } = await import('./settings')
    await updateConfig({ auto_repair_enabled: true })
    expect(put).toHaveBeenLastCalledWith('/config', { auto_repair_enabled: true })

    rememberAck('auto_repair_enabled')
    await updateConfig({ auto_repair_enabled: true })
    expect(put).toHaveBeenLastCalledWith('/config', {
      auto_repair_enabled: true,
      acknowledge_risk: true,
    })

    await updateConfig({ auto_repair_enabled: true }) // used up
    expect(put).toHaveBeenLastCalledWith('/config', { auto_repair_enabled: true })
  })
})

describe('repair runs send the acknowledgement for real runs only', () => {
  it('audio cleanup, stream sweep and sign-cue clean', async () => {
    const { api } = await import('./core')
    const post = api.post as unknown as ReturnType<typeof vi.fn>
    post.mockResolvedValue({ data: { result: {} } })
    const { runAudioCleanup } = await import('./system/audioCleanup')
    const { runSweep } = await import('./system/streamSweep')
    const { cleanSignCues } = await import('./system/repair')

    await runAudioCleanup({ scope: 'all' }, { dry_run: true })
    expect(post.mock.lastCall?.[1]).toMatchObject({ acknowledge_risk: false })
    await runAudioCleanup({ scope: 'all' }, { dry_run: false })
    expect(post.mock.lastCall?.[1]).toMatchObject({ acknowledge_risk: true })

    await runSweep({ scope: 'all' }, { extract: false, remove: true, dry_run: true })
    expect(post.mock.lastCall?.[1]).toMatchObject({ acknowledge_risk: false })
    await runSweep({ scope: 'all' }, { extract: false, remove: true, dry_run: false })
    expect(post.mock.lastCall?.[1]).toMatchObject({ acknowledge_risk: true })

    await cleanSignCues([{ path: '/a.srt', positions: [1], sha256: 'x' }])
    expect(post.mock.lastCall?.[1]).toMatchObject({ acknowledge_risk: true })
  })
})
