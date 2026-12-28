import { expect, it, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { SyncModal } from '../SyncModal'

const poll = vi.fn()
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))
vi.mock('@/api/client', () => ({
  getSyncEngines: async () => ({ ffsubsync: true, alass: true }),
  startVideoSync: async () => ({ job_id: 'a' }),
  getSyncJobStatus: (...args: unknown[]) => poll(...args),
}))

it('stops polling when the job has been lost, without reporting success', async () => {
  const complete = vi.fn()
  poll.mockRejectedValue({ response: { status: 404 } })
  render(<QueryClientProvider client={new QueryClient()}>
    <SyncModal episodeId={1} subtitlePath="/s.srt" videoPath="/v.mkv" onClose={vi.fn()} onComplete={complete} />
  </QueryClientProvider>)
  const start = await screen.findByText('sync_modal.start')
  await waitFor(() => expect(start).toBeEnabled())
  fireEvent.click(start)
  expect(await screen.findByRole('alert')).toHaveTextContent('sync_job.unknown')
  expect(poll).toHaveBeenCalledTimes(1)
  expect(complete).not.toHaveBeenCalled()
})

it('waits across queue, worker and one transient network failure', async () => {
  const { awaitSync } = await import('../useSyncJob')
  vi.useFakeTimers()
  try {
    poll.mockReset()
      .mockResolvedValueOnce({ status: 'queued' })
      .mockRejectedValueOnce({ response: { status: 503 } })
      .mockResolvedValueOnce({ status: 'running' })
      .mockResolvedValueOnce({ status: 'completed' })
    const task = awaitSync('queue')
    await vi.advanceTimersByTimeAsync(4500)
    expect(await task).toBeNull()
    expect(poll).toHaveBeenCalledTimes(4)
  } finally {
    vi.useRealTimers()
  }
})

it('rejects unknown responses and stops after repeated network errors', async () => {
  const { awaitSync } = await import('../useSyncJob')
  poll.mockResolvedValueOnce({ status: 'unexpected' })
  expect(await awaitSync('unknown')).toBe('unknown')
  vi.useFakeTimers()
  try {
    poll.mockReset().mockRejectedValue(new Error('offline'))
    const task = awaitSync('lost')
    await vi.advanceTimersByTimeAsync(3000)
    expect(await task).toBe('unknown')
    expect(poll).toHaveBeenCalledTimes(3)
  } finally {
    vi.useRealTimers()
  }
})
