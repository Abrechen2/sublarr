import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import { useActionLog } from '../useSystemApi'

const mockGet = vi.fn()

vi.mock('@/api/core', () => ({
  api: { get: (...args: unknown[]) => mockGet(...args) },
}))

beforeEach(() => {
  mockGet.mockClear()
  mockGet.mockResolvedValue({
    data: { data: [{ id: 1, action: 'downloaded' }], total: 1, page: 1, per_page: 50, total_pages: 1 },
  })
})

function wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return React.createElement(QueryClientProvider, { client: qc }, children)
}

describe('useActionLog', () => {
  it('returns the action log from GET /activity', async () => {
    const { result } = renderHook(() => useActionLog({}), { wrapper })
    await waitFor(() => expect(result.current.data).toBeDefined())
    expect(result.current.data!.data[0].action).toBe('downloaded')
    expect(mockGet).toHaveBeenCalledWith('/activity', { params: { page: 1, per_page: 50 } })
  })

  it('sends every filter as the API expects it', async () => {
    renderHook(
      () => useActionLog({
        page: 2, perPage: 20, groups: ['cleanup', 'delete'], seriesId: 7, instanceName: '',
        triggers: ['schedule', 'webhook'], q: 'hell',
      }),
      { wrapper },
    )
    await waitFor(() => expect(mockGet).toHaveBeenCalledWith('/activity', {
      params: {
        page: 2, per_page: 20, group: 'cleanup,delete', series_id: 7, instance_name: '',
        trigger: 'schedule,webhook', q: 'hell',
      },
    }))
  })
})
