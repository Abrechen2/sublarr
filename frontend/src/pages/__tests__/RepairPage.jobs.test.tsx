import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { RepairPage } from '../RepairPage'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown>) => (o ? `${k}:${JSON.stringify(o)}` : k),
  }),
}))
vi.mock('@/components/layout/PageHeader', () => ({
  PageHeader: ({ title }: { title: string }) => <h1>{title}</h1>,
}))
vi.mock('@/components/repair/NewVideosNote', () => ({ NewVideosNote: () => null }))

const mockGet = vi.fn()
const mockRun = vi.fn()
vi.mock('@/api/system/repair', () => ({
  getDuplicateDialogue: () => mockGet(),
  runDuplicateDialogue: (l?: string) => mockRun(l),
  cancelDuplicateDialogue: vi.fn(),
  requeueDuplicateDialogue: vi.fn(),
  scanDamaged: vi.fn(),
  startRepair: vi.fn(),
  getLanguageAgreement: () => Promise.resolve({ count: 0, scanned: false }),
  getSignCues: () => Promise.resolve({ count: 0, scanned: false }),
  getRepairStatus: () => Promise.resolve({ running: false, done: 0, total: 0 }),
}))

const running = {
  count: 0, groups: [], files_read: 0, capped: false, cancelled: false, scanned: false,
  finished_at: null, params: {},
  job: { running: true, done: 40, total: 4000, files_read: 37, cancel_requested: false, started_at: null, finished_at: null, error: '' },
}

function renderApp() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/repair/duplicate-dialogue']}>
        <Routes>
          <Route path="/repair/*" element={<RepairPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('a running job while the tool pages change', () => {
  beforeEach(() => {
    mockGet.mockReset().mockResolvedValue(running)
    mockRun.mockReset().mockResolvedValue(undefined)
  })

  it('is shown again on return and is never started again by navigating', async () => {
    renderApp()
    const progress = 'repair.duplicate_dialogue.progress:{"done":40,"total":4000,"files":37}'
    expect(await screen.findByText(progress)).toBeInTheDocument()

    fireEvent.click(screen.getAllByRole('link', { name: 'repair_nav.tools.damaged.title' })[0])
    expect(await screen.findByRole('heading', { name: 'repair_nav.tools.damaged.title' })).toBeInTheDocument()
    fireEvent.click(screen.getAllByRole('link', { name: 'repair_nav.tools.duplicate-dialogue.title' })[0])

    expect(await screen.findByText(progress)).toBeInTheDocument()
    expect(mockRun).not.toHaveBeenCalled()
  })
})
