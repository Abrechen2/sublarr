import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { UsageStatsTransparency } from '../UsageStatsTransparency'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string) => k }),
}))

const getLast = vi.fn()
vi.mock('@/api/system/usageStats', () => ({
  getUsageStatsLastPayload: () => getLast(),
}))

function renderIt(consent: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <UsageStatsTransparency consent={consent} />
    </QueryClientProvider>,
  )
}

describe('UsageStatsTransparency', () => {
  it('shows the install id and the exact last payload JSON', async () => {
    const payload = { install_id: 'abc', version: '1.23.0', arch: 'amd64' }
    getLast.mockResolvedValue({
      consent: 'granted',
      install_id: 'abc',
      endpoint_configured: true,
      last_payload: payload,
      sent_at: '2026-12-04T10:00:00+00:00',
    })
    renderIt('granted')
    const pre = await screen.findByTestId('usage-stats-last-payload')
    expect(pre.textContent).toBe(JSON.stringify(payload, null, 2))
    expect(screen.getByTestId('usage-stats-install-id').textContent).toBe('abc')
    expect(screen.getByTestId('usage-stats-status').textContent).toBe('usageStats.transparency.statusOn')
  })

  it('says nothing was sent and states the opt-in status when consent is off', async () => {
    getLast.mockResolvedValue({
      consent: 'unset',
      install_id: 'abc',
      endpoint_configured: true,
      last_payload: null,
      sent_at: null,
    })
    renderIt('unset')
    expect(await screen.findByTestId('usage-stats-no-payload')).toBeInTheDocument()
    expect(screen.getByTestId('usage-stats-status').textContent).toBe('usageStats.transparency.statusOff')
  })
})
