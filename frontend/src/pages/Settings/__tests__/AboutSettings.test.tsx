import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AboutSettings } from '../AboutSettings'

// ─── Mocks ────────────────────────────────────────────────────────────────────

import enCommon from '../../../i18n/locales/en/common.json'
import enSettings from '../../../i18n/locales/en/settings.json'

function lookupKey(ns: Record<string, unknown>, key: string): string | undefined {
  const parts = key.split('.')
  let v: unknown = ns
  for (const p of parts) {
    if (typeof v !== 'object' || v === null) return undefined
    v = (v as Record<string, unknown>)[p]
  }
  return typeof v === 'string' ? v : undefined
}

vi.mock('react-i18next', () => ({
  useTranslation: (ns?: string) => ({
    t: (key: string, opts?: string | Record<string, unknown>) => {
      if (typeof opts === 'string') return opts
      if (opts !== undefined && typeof opts === 'object' && 'count' in opts)
        return `${key}:${String(opts.count)}`
      if (key === 'whatsnew.title' && opts && 'version' in opts)
        return enCommon.whatsnew.title.replace('{{version}}', String(opts.version))
      const dict = ns === 'settings' ? enSettings : enCommon
      return lookupKey(dict, key) ?? key
    },
    i18n: { language: 'en', changeLanguage: vi.fn() },
  }),
}))

vi.mock('@/api/client', () => ({
  getHealth: vi.fn().mockResolvedValue({
    status: 'healthy',
    version: '0.33.0-beta',
    services: {},
  }),
}))

// ─── Test helpers ─────────────────────────────────────────────────────────────

function makeQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } })
}

function renderWithProviders(ui: React.ReactElement, version?: string) {
  const qc = makeQueryClient()
  if (version) qc.setQueryData(['health'], { version })
  return render(
    <QueryClientProvider client={qc}>
      <BrowserRouter>{ui}</BrowserRouter>
    </QueryClientProvider>,
  )
}

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('AboutSettings', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  // ── Layout ──────────────────────────────────────────────────────────────

  it('opens the matching 2.0 highlights from a release candidate badge', () => {
    renderWithProviders(<AboutSettings />, '2.0.0-rc.8')
    expect(screen.getByTestId('version-badge')).toHaveTextContent('2.0.0-rc.8')
    fireEvent.click(screen.getByRole('button', { name: "What's new in 2.0.0" }))
    expect(screen.getByText(enCommon.whatsnew.v200.studio_title)).toBeInTheDocument()
    expect(screen.getByText(enCommon.whatsnew.v200.mcp_title)).toBeInTheDocument()
  })

  it('never advertises unrelated highlights for an unknown release', () => {
    renderWithProviders(<AboutSettings />, '2.0.99-rc.1')
    expect(screen.getByTestId('version-badge')).toHaveTextContent('2.0.99-rc.1')
    expect(screen.queryByRole('button', { name: /what's new/i })).not.toBeInTheDocument()
  })

  it('renders inside a SettingsDetailLayout', () => {
    renderWithProviders(<AboutSettings />)
    expect(screen.getByTestId('settings-detail-layout')).toBeInTheDocument()
  })

  it('renders the page heading "About"', () => {
    renderWithProviders(<AboutSettings />)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('About')
  })

  it('renders the about-settings root container', () => {
    renderWithProviders(<AboutSettings />)
    expect(screen.getByTestId('about-settings')).toBeInTheDocument()
  })

  // ── Sections ────────────────────────────────────────────────────────────

  it('renders the section-version section', () => {
    renderWithProviders(<AboutSettings />)
    expect(screen.getByTestId('section-version')).toBeInTheDocument()
  })

  it('renders the section-links section', () => {
    renderWithProviders(<AboutSettings />)
    expect(screen.getByTestId('section-links')).toBeInTheDocument()
  })

  // ── GitHub link ─────────────────────────────────────────────────────────

  it('renders the GitHub Star link', () => {
    renderWithProviders(<AboutSettings />)
    const link = screen.getByTestId('link-github')
    expect(link).toBeInTheDocument()
    expect(link).toHaveAttribute('href', 'https://github.com/abrechen2/sublarr')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  // ── Donation link ───────────────────────────────────────────────────────

  it('renders the Donate link', () => {
    renderWithProviders(<AboutSettings />)
    const link = screen.getByTestId('link-donate')
    expect(link).toBeInTheDocument()
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  // ── Issues link ─────────────────────────────────────────────────────────

  it('renders the Report Issue link', () => {
    renderWithProviders(<AboutSettings />)
    const link = screen.getByTestId('link-issues')
    expect(link).toBeInTheDocument()
    expect(link).toHaveAttribute('href', 'https://github.com/abrechen2/sublarr/issues')
    expect(link).toHaveAttribute('target', '_blank')
  })

  // ── Usage statistics: informed consent ──────────────────────────────────

  it('links the privacy policy and names the controller next to the usage-stats toggle', () => {
    renderWithProviders(<AboutSettings />)
    expect(screen.getByTestId('usage-stats-toggle')).toBeInTheDocument()
    expect(screen.getAllByText('Usage statistics').length).toBeGreaterThan(0)
    const link = screen.getByTestId('usage-stats-privacy-link')
    expect(link).toHaveAttribute('href', 'https://www.abrechen2.de/en/sublarr/privacy/#usage-statistics')
    expect(link).toHaveAttribute('target', '_blank')
    expect(screen.getByTestId('usage-stats-controller')).toHaveTextContent('Controller: Dennis Wittke')
  })

  // ── abrechen2 credit ────────────────────────────────────────────────────

  it('credits abrechen2 next to the version info', () => {
    renderWithProviders(<AboutSettings />)
    const link = screen.getByRole('link', { name: 'A project by abrechen2' })
    expect(link).toHaveAttribute('href', 'https://www.abrechen2.de/en/')
    expect(screen.getByTestId('section-version')).toContainElement(link)
  })

  it('points to Finalarr in the version section', () => {
    renderWithProviders(<AboutSettings />)
    const link = screen.getByRole('link', { name: 'Finalarr' })
    expect(link).toHaveAttribute('href', 'https://github.com/Abrechen2/Finalarr')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByTestId('section-version')).toContainElement(link)
  })
})
