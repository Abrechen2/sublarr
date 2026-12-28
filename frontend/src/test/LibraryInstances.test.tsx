/**
 * Two Sonarr/Radarr instances (#69): the library page picks the instance in the
 * URL, asks for it, and passes it on when assigning profiles.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { LibraryPage } from '@/pages/Library'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: Record<string, unknown>) => {
      const base = key.split('.').pop() ?? key
      if (opts && typeof opts.count === 'number') return `${base} ${opts.count}`
      return base
    },
  }),
}))

const series = [
  { id: 1, title: 'Attack on Titan', seasons: 1, episodes: 1, episodes_with_files: 1, missing_count: 0, instance: 'Sonarr 4K' },
]

const mockUseLibrary = vi.fn()
const mockBulkMutate = vi.fn()
const mockAssignMutate = vi.fn()
let mockInstances: unknown

vi.mock('@/hooks/useApi', () => ({
  useLibrary: (...args: unknown[]) => {
    mockUseLibrary(...args)
    return { data: { series, movies: [] }, isLoading: false }
  },
  useInstances: () => ({ data: mockInstances }),
  useLanguageProfiles: () => ({ data: [{ id: 2, name: 'English Only', is_default: false }] }),
  useAssignProfile: () => ({ mutate: mockAssignMutate }),
  useBulkAssignProfile: () => ({ mutate: mockBulkMutate, isPending: false }),
  useConfig: () => ({ data: {} }),
}))

const mockNavigate = vi.fn()
vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>()
  return { ...actual, useNavigate: () => mockNavigate }
})

vi.mock('@/hooks/useWebSocket', () => ({ useWebSocket: () => undefined }))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))
vi.mock('@/components/library/LibraryCard', () => ({
  LibraryCard: ({ item, onClick }: { item: { title: string }; onClick: () => void }) => (
    <button data-testid="library-card" onClick={onClick}>{item.title}</button>
  ),
}))
vi.mock('@/components/library/VirtualLibraryTable', () => ({
  VirtualLibraryTable: ({
    items,
    onProfileChange,
    onToggleSeries,
  }: {
    items: Array<{ id: number; title: string }>
    onProfileChange: (id: number, profileId: number) => void
    onToggleSeries: (id: number) => void
  }) => (
    <div>
      {items.map((i) => (
        <div key={i.id}>
          <button data-testid="row-assign" onClick={() => onProfileChange(i.id, 2)} />
          <button data-testid="row-select" onClick={() => onToggleSeries(i.id)} />
        </div>
      ))}
    </div>
  ),
}))
vi.mock('@/components/shared/FilterChips', () => ({ FilterChips: () => null }))
vi.mock('@/components/filters/FilterPresetMenu', () => ({ FilterPresetMenu: () => null }))
const mockBatchSearch = vi.fn()
const mockAutoSyncBulk = vi.fn()
const mockSyncStatus = vi.fn()
vi.mock('@/api/client', () => ({ getSyncJobStatus: (...a: unknown[]) => mockSyncStatus(...a), autoSyncBulk: (...a: unknown[]) => mockAutoSyncBulk(...a), startSeriesBatchSearch: (...a: unknown[]) => mockBatchSearch(...a) }))

function Where() {
  const loc = useLocation()
  return <div data-testid="where">{loc.pathname + loc.search}</div>
}

function renderLibrary(url: string) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[url]}>
        <LibraryPage />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const TWO = {
  sonarr: ['Sonarr 1', 'Sonarr 4K'],
  radarr: ['Radarr 1', 'Radarr 4K'],
  default: { sonarr: 'Sonarr 1', radarr: 'Radarr 1' },
}

describe('Library with two instances', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.setItem('library_view_mode', 'table')
    mockInstances = TWO
  })

  it('asks for the instance named in the URL', () => {
    renderLibrary('/library?sonarr=Sonarr%204K')
    expect(mockUseLibrary).toHaveBeenLastCalledWith({ sonarrInstance: 'Sonarr 4K', radarrInstance: null })
    expect(screen.getAllByRole('combobox').some((s) => (s as HTMLSelectElement).value === 'Sonarr 4K')).toBe(true)
  })

  it('writes the selection to the URL and requests it', () => {
    renderLibrary('/library')
    const select = screen.getAllByRole('combobox').find((s) =>
      Array.from((s as HTMLSelectElement).options).some((o) => o.value === 'Sonarr 4K'),
    )!
    fireEvent.change(select, { target: { value: 'Sonarr 4K' } })
    expect(screen.getByTestId('where').textContent).toBe('/library?sonarr=Sonarr+4K')
    expect(mockUseLibrary).toHaveBeenLastCalledWith({ sonarrInstance: 'Sonarr 4K', radarrInstance: null })
    fireEvent.change(select, { target: { value: 'Sonarr 1' } })
    expect(screen.getByTestId('where').textContent).toBe('/library')
  })

  it('keeps the movie selection under ?radarr=', () => {
    renderLibrary('/library')
    fireEvent.click(screen.getByTestId('tab-movies'))
    const select = screen.getAllByRole('combobox').find((s) =>
      Array.from((s as HTMLSelectElement).options).some((o) => o.value === 'Radarr 4K'),
    )!
    fireEvent.change(select, { target: { value: 'Radarr 4K' } })
    expect(screen.getByTestId('where').textContent).toBe('/library?radarr=Radarr+4K')
    expect(mockUseLibrary).toHaveBeenLastCalledWith({ sonarrInstance: null, radarrInstance: 'Radarr 4K' })
  })

  it('assigns a single profile in the selected instance', () => {
    renderLibrary('/library?sonarr=Sonarr%204K')
    fireEvent.click(screen.getByTestId('row-assign'))
    expect(mockAssignMutate).toHaveBeenCalledWith({
      type: 'series',
      arrId: 1,
      profileId: 2,
      instance: 'Sonarr 4K',
    })
  })

  it('assigns profiles in bulk in the selected instance', () => {
    renderLibrary('/library?sonarr=Sonarr%204K')
    fireEvent.click(screen.getByTestId('row-select'))
    fireEvent.change(screen.getByTestId('library-bulk-profile-select'), { target: { value: '2' } })
    expect(mockBulkMutate).toHaveBeenCalledWith(
      { type: 'series', arrIds: [1], profileId: 2, instance: 'Sonarr 4K' },
      expect.any(Object),
    )
  })

  it('opens a title with its instance', () => {
    localStorage.setItem('library_view_mode', 'grid')
    renderLibrary('/library?sonarr=Sonarr%204K')
    fireEvent.click(screen.getByTestId('library-card'))
    expect(mockNavigate).toHaveBeenCalledWith('/library/series/1?instance=Sonarr%204K')
  })
})

describe('Library listing the default selection of a reordered install', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.setItem('library_view_mode', 'table')
    // [B, A]: nothing is selected in the URL, the list is B's and every title says so
    mockInstances = { ...TWO, sonarr: ['Sonarr 4K', 'Sonarr 1'], default: { sonarr: 'Sonarr 4K', radarr: 'Radarr 1' } }
  })

  it('assigns, bulk-assigns and batch-searches in the instance the title carries', () => {
    renderLibrary('/library')
    fireEvent.click(screen.getByTestId('row-assign'))
    expect(mockAssignMutate).toHaveBeenCalledWith({ type: 'series', arrId: 1, profileId: 2, instance: 'Sonarr 4K' })
    fireEvent.click(screen.getByTestId('row-select'))
    fireEvent.change(screen.getByTestId('library-bulk-profile-select'), { target: { value: '2' } })
    expect(mockBulkMutate).toHaveBeenCalledWith(
      { type: 'series', arrIds: [1], profileId: 2, instance: 'Sonarr 4K' },
      expect.any(Object),
    )
    fireEvent.click(screen.getByText('search_all_missing'))
    expect(mockBatchSearch).toHaveBeenCalledWith([1], 'Sonarr 4K')
  })

  it('syncs the library of the instance the listed titles belong to', () => {
    mockAutoSyncBulk.mockResolvedValue({ total_items: 0 })
    renderLibrary('/library')
    fireEvent.click(screen.getByTestId('library-bulk-sync-toggle'))
    fireEvent.click(screen.getByTestId('library-bulk-sync-start'))
    expect(mockAutoSyncBulk).toHaveBeenCalledWith('library', undefined, undefined, 'Sonarr 4K')
  })

  it('finishes a batch with rejected jobs and never offers alass without a reference', async () => {
    mockAutoSyncBulk.mockResolvedValue({ total_items: 2, job_id: 'batch' })
    mockSyncStatus.mockResolvedValue({ status: 'completed', result: { completed: 1, failed: 1, total: 2 } })
    renderLibrary('/library')
    fireEvent.click(screen.getByTestId('library-bulk-sync-toggle'))
    expect(screen.queryByText('alass')).not.toBeInTheDocument()
    fireEvent.click(screen.getByTestId('library-bulk-sync-start'))
    await screen.findByTestId('library-bulk-sync-start')
    expect(mockSyncStatus).toHaveBeenCalledWith('batch')
  })

  it('opens a title with the instance it carries', () => {
    localStorage.setItem('library_view_mode', 'grid')
    renderLibrary('/library')
    fireEvent.click(screen.getByTestId('library-card'))
    expect(mockNavigate).toHaveBeenCalledWith('/library/series/1?instance=Sonarr%204K')
  })
})

describe('Library with one instance', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.setItem('library_view_mode', 'grid')
    mockInstances = { sonarr: ['Sonarr'], radarr: ['Radarr'], default: { sonarr: 'Sonarr', radarr: 'Radarr' } }
  })

  it('has no instance control and requests no instance; a link carries the title\'s own instance', () => {
    series[0].instance = 'Sonarr'
    renderLibrary('/library')
    expect(screen.queryAllByRole('combobox').every((s) => !(s as HTMLSelectElement).textContent?.includes('Sonarr'))).toBe(true)
    expect(mockUseLibrary).toHaveBeenLastCalledWith({ sonarrInstance: null, radarrInstance: null })
    fireEvent.click(screen.getByTestId('library-card'))
    expect(mockNavigate).toHaveBeenCalledWith('/library/series/1?instance=Sonarr')
    series[0].instance = 'Sonarr 4K'
  })
})
