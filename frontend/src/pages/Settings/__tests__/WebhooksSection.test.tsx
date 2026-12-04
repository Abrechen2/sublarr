import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'

// ─── Mocks ───────────────────────────────────────────────────────────────────

const mockToast = vi.fn()
const mockClipboardWrite = vi.fn()

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: string | Record<string, unknown>) => {
      if (typeof opts === 'string') return opts
      if (opts !== undefined && typeof opts === 'object' && 'count' in opts)
        return `${key}:${String(opts.count)}`
      return key
    },
  }),
}))

let mockInstances: unknown
vi.mock('@/hooks/useApi', () => ({
  useInstances: () => ({ data: mockInstances }),
}))

vi.mock('@/components/shared/Toast', () => ({
  toast: (...args: unknown[]) => mockToast(...args),
}))

vi.mock('@/components/settings/SettingsSection', () => ({
  SettingsSection: ({ title, children }: { title: string; children: React.ReactNode }) => (
    <div>
      <h2>{title}</h2>
      {children}
    </div>
  ),
}))

// Covered by its own test; it needs a QueryClient.
vi.mock('@/pages/Settings/connections/WebhookSecretSection', () => ({
  WebhookSecretSection: () => null,
}))

vi.mock('@/components/shared/SettingRow', () => ({
  SettingRow: ({ label, children }: { label: string; children: React.ReactNode }) => (
    <div>
      <label>{label}</label>
      {children}
    </div>
  ),
}))

// ─── Tests ───────────────────────────────────────────────────────────────────

import React from 'react'
import { WebhooksSection } from '../connections/WebhooksSection'

function renderSection() {
  return render(<WebhooksSection />)
}

describe('WebhooksSection', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockInstances = undefined
    Object.defineProperty(navigator, 'clipboard', {
      writable: true,
      value: { writeText: mockClipboardWrite.mockResolvedValue(undefined) },
    })
  })

  it('renders webhook URL for sonarr', () => {
    renderSection()
    const el = screen.getByTestId('webhook-url-sonarr')
    expect(el.textContent).toContain('/api/v1/webhook/sonarr')
  })

  it('renders webhook URL for radarr', () => {
    renderSection()
    const el = screen.getByTestId('webhook-url-radarr')
    expect(el.textContent).toContain('/api/v1/webhook/radarr')
  })

  it('renders webhook URL for jellyfin', () => {
    renderSection()
    const el = screen.getByTestId('webhook-url-jellyfin')
    expect(el.textContent).toContain('/api/v1/webhook/jellyfin')
  })

  it('copies URL and shows toast when copy button clicked', () => {
    renderSection()
    fireEvent.click(screen.getByTestId('webhook-copy-sonarr'))
    expect(mockClipboardWrite).toHaveBeenCalledWith(expect.stringContaining('/api/v1/webhook/sonarr'))
    expect(mockToast).toHaveBeenCalledWith('webhooks_page.copied')
  })

  it('shows no per-instance rows for a single instance', () => {
    mockInstances = {
      sonarr: ['Sonarr'],
      radarr: ['Radarr'],
      default: { sonarr: 'Sonarr', radarr: 'Radarr' },
      webhook_urls: {
        sonarr: { Sonarr: '/api/v1/webhook/sonarr?instance=Sonarr' },
        radarr: { Radarr: '/api/v1/webhook/radarr?instance=Radarr' },
      },
    }
    renderSection()
    expect(screen.queryByTestId('webhook-url-sonarr-Sonarr')).toBeNull()
    expect(screen.queryByTestId('webhook-url-radarr-Radarr')).toBeNull()
  })

  it('shows a copyable webhook URL per instance when there are several (#69)', () => {
    mockInstances = {
      sonarr: ['Sonarr 1', 'Sonarr 4K'],
      radarr: ['Radarr'],
      default: { sonarr: 'Sonarr 1', radarr: 'Radarr' },
      webhook_urls: {
        sonarr: {
          'Sonarr 1': '/api/v1/webhook/sonarr?instance=Sonarr%201',
          'Sonarr 4K': '/api/v1/webhook/sonarr?instance=Sonarr%204K',
        },
        radarr: { Radarr: '/api/v1/webhook/radarr?instance=Radarr' },
      },
    }
    renderSection()
    const url = screen.getByTestId('webhook-url-sonarr-Sonarr 4K')
    expect(url.textContent).toContain('/api/v1/webhook/sonarr?instance=Sonarr%204K')
    expect(url.textContent).toMatch(/^https?:\/\//)
    expect(screen.getByTestId('webhook-url-sonarr-Sonarr 1')).toBeInTheDocument()
    expect(screen.queryByTestId('webhook-url-radarr-Radarr')).toBeNull()
    fireEvent.click(screen.getByTestId('webhook-copy-sonarr-Sonarr 4K'))
    expect(mockClipboardWrite).toHaveBeenCalledWith(
      expect.stringContaining('/api/v1/webhook/sonarr?instance=Sonarr%204K'),
    )
  })
})
