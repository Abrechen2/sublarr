import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RepairPage } from '../RepairPage'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock('@/components/layout/PageHeader', () => ({
  PageHeader: ({ title, subtitle }: { title: string; subtitle?: string }) => (
    <div>
      <h1>{title}</h1>
      <p>{subtitle}</p>
    </div>
  ),
}))
const panel = (name: string) => () => <div data-testid={`panel-${name}`} />
vi.mock('@/components/repair/SubtitleRepairPanel', () => ({ SubtitleRepairPanel: panel('damaged') }))
vi.mock('@/components/repair/WrongEpisodePanel', () => ({ WrongEpisodePanel: panel('wrong-episode') }))
vi.mock('@/components/repair/DuplicateDialoguePanel', () => ({
  DuplicateDialoguePanel: ({ language }: { language: string }) => (
    <div data-testid="panel-duplicate-dialogue">{`lang=${language}`}</div>
  ),
}))
vi.mock('@/components/repair/LanguageAgreementPanel', () => ({ LanguageAgreementPanel: panel('language-agreement') }))
vi.mock('@/components/repair/SignCuePanel', () => ({ SignCuePanel: panel('sign-cues') }))
vi.mock('@/components/repair/StreamSweepPanel', () => ({ StreamSweepPanel: panel('stream-sweep') }))
vi.mock('@/components/repair/AudioCleanupPanel', () => ({ AudioCleanupPanel: panel('audio-cleanup') }))
// The navigation shows hit counts from the stored results: no stored result here.
vi.mock('@/api/system/repair', () => ({
  getDuplicateDialogue: () => Promise.resolve({ count: 156, scanned: true }),
  getLanguageAgreement: () => Promise.resolve({ count: 0, scanned: false }),
  getSignCues: () => Promise.reject(new Error('503')),
}))
vi.mock('@/components/repair/NewVideosNote', () => ({ NewVideosNote: () => <div data-testid="note" /> }))

function Where() {
  const { pathname, search } = useLocation()
  return <div data-testid="where">{pathname + search}</div>
}

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/repair/*" element={<RepairPage />} />
        </Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('RepairPage', () => {
  it('opens the first tool for /repair, keeping the query', async () => {
    renderAt('/repair?lang=en')
    expect(await screen.findByTestId('panel-damaged')).toBeInTheDocument()
    expect(screen.getByTestId('where').textContent).toBe('/repair/damaged?lang=en')
  })

  it('gives every tool its own URL with its panel, title and the three sections', async () => {
    renderAt('/repair/duplicate-dialogue')
    expect(await screen.findByTestId('panel-duplicate-dialogue')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'repair_nav.tools.duplicate-dialogue.title' })).toBeInTheDocument()
    for (const id of ['scope', 'results', 'safety']) {
      expect(screen.getByTestId(`repair-section-${id}`)).toBeInTheDocument()
    }
    expect(screen.getByTestId('repair-warning')).toBeInTheDocument()
    expect(screen.getByTestId('repair-nav')).toBeInTheDocument()
  })

  it('sends an unknown tool to the first one', async () => {
    renderAt('/repair/nope')
    expect(await screen.findByTestId('panel-damaged')).toBeInTheDocument()
  })

  it('shares one language filter between the tools through the URL', async () => {
    renderAt('/repair/duplicate-dialogue?lang=ja')
    expect(await screen.findByText('lang=ja')).toBeInTheDocument()
    expect(screen.getByTestId('repair-language')).toHaveValue('ja')
    fireEvent.change(screen.getByTestId('repair-language'), { target: { value: 'fr' } })
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/repair/duplicate-dialogue?lang=fr'))
  })

  it('shows no language filter on a video-file tool', async () => {
    renderAt('/repair/stream-sweep')
    expect(await screen.findByTestId('panel-stream-sweep')).toBeInTheDocument()
    expect(screen.queryByTestId('repair-language')).toBeNull()
  })

  it('lists the tools in groups with a link to the statistics and filters them by search', async () => {
    renderAt('/repair/damaged')
    await screen.findByTestId('panel-damaged')
    const nav = screen.getByTestId('repair-nav')
    expect(nav.querySelectorAll('a[href^="/repair/"]')).toHaveLength(8)
    expect(nav.querySelector('a[href="/repair/analysis"]')).toBeInTheDocument()
    expect(screen.getByTestId('repair-nav-statistics')).toHaveAttribute('href', '/statistics#repair-cleanup')
    fireEvent.change(screen.getByPlaceholderText('repair_nav.search'), { target: { value: 'zzz' } })
    expect(nav.querySelectorAll('a[href^="/repair/"]')).toHaveLength(0)
  })

  it('shows the evaluation link or the "no tool" message, never both', async () => {
    renderAt('/repair/damaged')
    await screen.findByTestId('panel-damaged')
    const search = screen.getByPlaceholderText('repair_nav.search')
    fireEvent.change(search, { target: { value: 'statistics' } })
    expect(screen.getByTestId('repair-nav-statistics')).toBeInTheDocument()
    expect(screen.queryByText('repair_nav.no_match')).toBeNull()
    fireEvent.change(search, { target: { value: 'zzz' } })
    expect(screen.queryByTestId('repair-nav-statistics')).toBeNull()
    expect(screen.getByText('repair_nav.no_match')).toBeInTheDocument()
  })

  it('shows hit counts in the navigation from stored results only, and none for a failed or never-run one', async () => {
    renderAt('/repair/damaged')
    expect(await screen.findByTestId('repair-nav-count-duplicate-dialogue')).toHaveTextContent('156')
    expect(screen.queryByTestId('repair-nav-count-language-agreement')).toBeNull()
    expect(screen.queryByTestId('repair-nav-count-sign-cues')).toBeNull()
  })
})
