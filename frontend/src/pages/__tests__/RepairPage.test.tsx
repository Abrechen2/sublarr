import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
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
vi.mock('@/components/repair/NewVideosNote', () => ({ NewVideosNote: () => <div data-testid="note" /> }))

function Where() {
  const { pathname, search } = useLocation()
  return <div data-testid="where">{pathname + search}</div>
}

function renderAt(url: string) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/repair/*" element={<RepairPage />} />
      </Routes>
      <Where />
    </MemoryRouter>,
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
    expect(nav.querySelectorAll('a[href^="/repair/"]')).toHaveLength(7)
    expect(screen.getByTestId('repair-nav-statistics')).toHaveAttribute('href', '/statistics#repair-cleanup')
    fireEvent.change(screen.getByPlaceholderText('repair_nav.search'), { target: { value: 'zzz' } })
    expect(nav.querySelectorAll('a[href^="/repair/"]')).toHaveLength(0)
  })
})
