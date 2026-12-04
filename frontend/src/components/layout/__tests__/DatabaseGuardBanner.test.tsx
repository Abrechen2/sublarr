import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { useHealth } from '@/hooks/useApi'
import { createDatabaseBackup } from '@/api/health'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: Record<string, string>) =>
      opts ? `${key}:${Object.values(opts).join(',')}` : key,
  }),
}))
vi.mock('@/hooks/useApi', () => ({ useHealth: vi.fn() }))
vi.mock('@/api/health', () => ({ createDatabaseBackup: vi.fn() }))

import { DatabaseGuardBanner } from '../DatabaseGuardBanner'

const health = (database: unknown) => ({ data: { status: 'healthy', database } }) as never
const ok = { status: 'ok', message: 'ok' }

describe('DatabaseGuardBanner', () => {
  beforeEach(() => vi.clearAllMocks())

  it('renders nothing when the checks are fine', () => {
    vi.mocked(useHealth).mockReturnValue(
      health({ quick_check: ok, persistent_volume: { persistent: true }, needs_attention: false }),
    )
    expect(render(<DatabaseGuardBanner />).container.firstChild).toBeNull()
  })

  it('renders nothing for an unknown volume state', () => {
    vi.mocked(useHealth).mockReturnValue(
      health({ quick_check: ok, persistent_volume: { persistent: null }, needs_attention: false }),
    )
    expect(render(<DatabaseGuardBanner />).container.firstChild).toBeNull()
  })

  it('renders nothing for an old backend without the database block', () => {
    vi.mocked(useHealth).mockReturnValue({ data: { status: 'healthy' } } as never)
    expect(render(<DatabaseGuardBanner />).container.firstChild).toBeNull()
  })

  it('shows the red pill and the corruption message when quick_check failed', () => {
    vi.mocked(useHealth).mockReturnValue(
      health({
        quick_check: { status: 'failed', message: 'page 4 broken' },
        persistent_volume: { persistent: true },
        needs_attention: true,
      }),
    )
    render(<DatabaseGuardBanner />)
    expect(screen.getByTestId('database-guard-pill')).toBeInTheDocument()
    expect(screen.getByTestId('database-guard-corrupt').textContent).toContain('page 4 broken')
    expect(screen.queryByTestId('database-guard-ephemeral')).toBeNull()
  })

  it('warns about a non-persistent volume and backs up on click', async () => {
    vi.mocked(useHealth).mockReturnValue(
      health({ quick_check: ok, persistent_volume: { persistent: false }, needs_attention: true }),
    )
    vi.mocked(createDatabaseBackup).mockResolvedValue({ filename: 'b.db', path: '/x/b.db' })
    render(<DatabaseGuardBanner />)
    expect(screen.getByTestId('database-guard-ephemeral')).toBeInTheDocument()
    fireEvent.click(screen.getByTestId('database-guard-backup'))
    await waitFor(() => expect(screen.getByTestId('database-guard-done').textContent).toContain('b.db'))
  })

  it('reports a failed backup', async () => {
    vi.mocked(useHealth).mockReturnValue(
      health({ quick_check: ok, persistent_volume: { persistent: false }, needs_attention: true }),
    )
    vi.mocked(createDatabaseBackup).mockRejectedValue(new Error('x'))
    render(<DatabaseGuardBanner />)
    fireEvent.click(screen.getByTestId('database-guard-backup'))
    await waitFor(() => expect(screen.getByTestId('database-guard-error')).toBeInTheDocument())
  })
})
