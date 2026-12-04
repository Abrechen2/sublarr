import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { ProviderLeaderboard } from '../ProviderLeaderboard'

vi.mock('@/api/providers', async (orig) => ({
  ...(await orig<typeof import('@/api/providers')>()),
  getProviderLeaderboard: vi.fn(async (days: number) => ({
    days,
    providers: [
      { rank: 1, provider: 'alpha', downloads: 10, in_use: 8, in_use_share: 0.8, avg_score: 112.5, ass_share: 0.25, last_download_at: null },
      { rank: 2, provider: 'beta', downloads: 4, in_use: 1, in_use_share: 0.25, avg_score: 90, ass_share: 0, last_download_at: null },
    ],
  })),
}))

function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ProviderLeaderboard /></QueryClientProvider>)
}

describe('ProviderLeaderboard', () => {
  it('lists the providers in rank order with what stayed', async () => {
    renderIt()
    expect(await screen.findByText('alpha')).toBeTruthy()
    expect(screen.getByText('beta')).toBeTruthy()
    expect(screen.getByText('8 (80%)')).toBeTruthy()
    expect(screen.getByText('112.5')).toBeTruthy()
    const names = screen.getAllByRole('row').map((r) => r.textContent ?? '')
    expect(names[1]).toContain('alpha')
    expect(names[2]).toContain('beta')
  })
})
