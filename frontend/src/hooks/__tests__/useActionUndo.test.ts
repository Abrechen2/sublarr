import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import i18n from '@/i18n'
import type { ActionLogEntry } from '@/api/system/activity'
import { useActionUndo } from '../useActionUndo'

const mockGet = vi.fn()
const mockPost = vi.fn()
const toast = vi.fn()

vi.mock('@/api/core', () => ({
  api: {
    get: (...args: unknown[]) => mockGet(...args),
    post: (...args: unknown[]) => mockPost(...args),
  },
}))
vi.mock('@/components/shared/Toast', () => ({ toast: (...args: unknown[]) => toast(...args) }))

const ENTRY = {
  id: 7,
  subject_title: "Hell's Paradise",
  episode_label: 'S01E03',
  undo: { kind: 'sub_bak' },
} as unknown as ActionLogEntry

let qc: QueryClient
function wrapper({ children }: { children: React.ReactNode }) {
  return React.createElement(QueryClientProvider, { client: qc }, children)
}

function httpError(status: number, data: unknown) {
  return Object.assign(new Error('Request failed'), { isAxiosError: true, response: { status, data } })
}

beforeAll(async () => {
  await i18n.changeLanguage('de')
})

beforeEach(() => {
  mockGet.mockReset()
  mockPost.mockReset()
  toast.mockReset()
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
})

describe('useActionUndo', () => {
  it('posts the undo, reports the server result and refreshes the list', async () => {
    const invalidate = vi.spyOn(qc, 'invalidateQueries')
    mockPost.mockResolvedValue({ status: 200, data: { status: 'undone', entry: ENTRY } })
    const { result } = renderHook(() => useActionUndo(), { wrapper })

    await act(async () => { result.current.undo(ENTRY) })

    await waitFor(() => expect(toast).toHaveBeenCalled())
    expect(mockPost).toHaveBeenCalledWith('/activity/7/undo')
    expect(toast).toHaveBeenCalledWith("Rückgängig gemacht: Hell's Paradise · S01E03", 'success')
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['activity'] })
    expect(result.current.pending.has(7)).toBe(false)
  })

  it('shows the refusal the server gave, in German, and refreshes', async () => {
    const invalidate = vi.spyOn(qc, 'invalidateQueries')
    mockPost.mockRejectedValue(
      httpError(409, { code: 'changed_since', error: 'The file was changed after this action.' }),
    )
    const { result } = renderHook(() => useActionUndo(), { wrapper })

    await act(async () => { result.current.undo(ENTRY) })

    await waitFor(() => expect(toast).toHaveBeenCalled())
    const [message, type] = toast.mock.calls[0]
    expect(type).toBe('error')
    expect(message).toContain('Rückgängig nicht möglich')
    expect(message).toContain('neuere Fassung')
    expect(invalidate).toHaveBeenCalled()
  })

  it('falls back to the server text for an unknown code', async () => {
    mockPost.mockRejectedValue(httpError(409, { code: 'something_new', error: 'Server says no.' }))
    const { result } = renderHook(() => useActionUndo(), { wrapper })
    await act(async () => { result.current.undo(ENTRY) })
    await waitFor(() => expect(toast).toHaveBeenCalled())
    expect(toast.mock.calls[0][0]).toContain('Server says no.')
  })

  it('follows a background restore until the server says it ended', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    mockPost.mockResolvedValue({
      status: 202,
      data: { status: 'running', handle: 'abc123', estimate_minutes: 2, entry: ENTRY },
    })
    mockGet
      .mockResolvedValueOnce({ data: { status: 'running', estimate_minutes: 2 } })
      .mockResolvedValueOnce({ data: { status: 'done', entry: ENTRY } })
    const { result } = renderHook(() => useActionUndo(), { wrapper })

    await act(async () => { result.current.undo(ENTRY) })
    expect(result.current.pending.has(7)).toBe(true)
    expect(toast).toHaveBeenCalledWith(expect.stringContaining('etwa 2 Minuten'), 'info')

    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    vi.useRealTimers()

    await waitFor(() => expect(result.current.pending.has(7)).toBe(false))
    expect(mockGet).toHaveBeenCalledWith('/activity/undo/jobs/abc123')
    expect(toast).toHaveBeenLastCalledWith("Rückgängig gemacht: Hell's Paradise · S01E03", 'success')
  })

  it('reports a background restore that failed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    mockPost.mockResolvedValue({ status: 202, data: { status: 'running', handle: 'h1', estimate_minutes: 1, entry: ENTRY } })
    mockGet.mockResolvedValue({
      data: { status: 'failed', code: 'changed_since', message: 'changed' },
    })
    const { result } = renderHook(() => useActionUndo(), { wrapper })

    await act(async () => { result.current.undo(ENTRY) })
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    vi.useRealTimers()

    await waitFor(() => expect(toast).toHaveBeenLastCalledWith(expect.stringContaining('neuere Fassung'), 'error'))
  })
})
