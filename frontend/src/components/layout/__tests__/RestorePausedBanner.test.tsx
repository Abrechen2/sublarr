import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, act } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))
vi.mock('@/api/health', () => ({ getHealth: vi.fn() }))

import { getHealth } from '@/api/health'
import { clearRestorePaused, markRestorePaused } from '@/lib/restorePause'
import { RESTORE_POLL_MS, RestorePausedBanner } from '../RestorePausedBanner'

function renderBanner(client = new QueryClient()) {
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  render(
    <QueryClientProvider client={client}>
      <RestorePausedBanner />
    </QueryClientProvider>,
  )
  return invalidate
}

describe('RestorePausedBanner', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.mocked(getHealth).mockReset()
    clearRestorePaused()
  })
  afterEach(() => vi.useRealTimers())

  it('shows nothing while the backend is not restoring', () => {
    renderBanner()
    expect(screen.queryByTestId('restore-paused-banner')).toBeNull()
  })

  it('shows the notice once a request was answered with restore_paused', () => {
    renderBanner()
    act(() => markRestorePaused())
    expect(screen.getByTestId('restore-paused-banner')).toBeTruthy()
  })

  it('keeps waiting while the backend still refuses, then reloads every query', async () => {
    vi.mocked(getHealth)
      .mockRejectedValueOnce(new Error('503'))
      .mockResolvedValue({} as never)
    const invalidate = renderBanner()
    act(() => markRestorePaused())

    await act(() => vi.advanceTimersByTimeAsync(RESTORE_POLL_MS))
    expect(screen.getByTestId('restore-paused-banner')).toBeTruthy()
    expect(invalidate).not.toHaveBeenCalled()

    await act(() => vi.advanceTimersByTimeAsync(RESTORE_POLL_MS))
    expect(screen.queryByTestId('restore-paused-banner')).toBeNull()
    expect(invalidate).toHaveBeenCalledTimes(1)
  })
})
