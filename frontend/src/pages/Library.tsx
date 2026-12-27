import { matchesSeriesChip } from './libraryChips'
import { useState, useMemo, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useLibrary, useInstances, useLanguageProfiles, useAssignProfile, useBulkAssignProfile, useConfig } from '@/hooks/useApi'
import { strVal } from '@/lib/configUtils'
import { FilterPresetMenu } from '@/components/filters/FilterPresetMenu'
import type { SeriesInfo, MovieInfo, SyncBatchProgress, SyncBatchComplete, FilterGroup } from '@/lib/types'
import { Tv, Film, Loader2, Settings, ChevronLeft, ChevronRight, Search, RefreshCw, X, LayoutGrid, List } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { autoSyncBulk, startSeriesBatchSearch } from '@/api/client'
import { useWebSocket } from '@/hooks/useWebSocket'
import { toast } from '@/components/shared/Toast'
import { LibraryCard } from '@/components/library/LibraryCard'
import { InstanceSwitch } from '@/components/library/InstanceSwitch'
import { VirtualLibraryTable } from '@/components/library/VirtualLibraryTable'
import { FilterChips } from '@/components/shared/FilterChips'

type Tab = 'series' | 'movies'
type SortKey = 'title' | 'missing' | 'episodes'
type SortDir = 'asc' | 'desc'
type LibraryChip = 'all' | 'missing' | 'low_score' | 'anime' | 'complete'

function Pagination({ page, totalPages, total, pageSize, onPageChange, t }: {
  page: number
  totalPages: number
  total: number
  pageSize: number
  onPageChange: (p: number) => void
  t: (key: string, opts?: Record<string, unknown>) => string
}) {
  const start = (page - 1) * pageSize + 1
  const end = Math.min(page * pageSize, total)

  const pages: (number | '...')[] = []
  if (totalPages <= 7) {
    for (let i = 1; i <= totalPages; i++) pages.push(i)
  } else {
    pages.push(1)
    if (page > 3) pages.push('...')
    for (let i = Math.max(2, page - 1); i <= Math.min(totalPages - 1, page + 1); i++) {
      pages.push(i)
    }
    if (page < totalPages - 2) pages.push('...')
    pages.push(totalPages)
  }

  return (
    <div className="flex items-center justify-between flex-wrap gap-3 mt-3">
      <span className="text-xs text-secondary">
        {t('pagination.show', { start, end, total })}
      </span>
      <div className="flex items-center gap-1">
        <button
          data-testid="pagination-prev"
          onClick={() => onPageChange(page - 1)}
          disabled={page <= 1}
          className="p-1.5 rounded-md transition-colors disabled:opacity-30 text-secondary"
        >
          <ChevronLeft size={14} />
        </button>
        {pages.map((p, i) =>
          p === '...' ? (
            <span key={`dots-${i}`} className="px-1 text-xs text-muted">...</span>
          ) : (
            <button
              key={p}
              onClick={() => onPageChange(p as number)}
              className="min-w-[28px] h-7 rounded-md text-xs font-medium transition-all"
              style={{
                backgroundColor: p === page ? 'var(--accent)' : 'var(--bg-surface)',
                color: p === page ? '#fff' : 'var(--text-secondary)',
                border: `1px solid ${p === page ? 'var(--accent)' : 'var(--border)'}`,
              }}
            >
              {p}
            </button>
          )
        )}
        <button
          data-testid="pagination-next"
          onClick={() => onPageChange(page + 1)}
          disabled={page >= totalPages}
          className="p-1.5 rounded-md transition-colors disabled:opacity-30 text-secondary"
        >
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  )
}


// ─── Bulk Sync Panel ──────────────────────────────────────────────────────────

interface SyncState {
  isRunning: boolean
  current: number
  total: number
  completed: number
  failed: number
  filePath: string
}

const INITIAL_SYNC_STATE: SyncState = {
  isRunning: false,
  current: 0,
  total: 0,
  completed: 0,
  failed: 0,
  filePath: '',
}

function BulkSyncPanel({
  series,
  onProgress,
  onComplete,
}: {
  series: SeriesInfo[]
  onProgress: (d: SyncBatchProgress) => void
  onComplete: (d: SyncBatchComplete) => void
}) {
  const { t: tText } = useTranslation('common')
  const { t } = useTranslation('library')
  const [scope, setScope] = useState<'series' | 'library'>('library')
  const [selectedSeriesId, setSelectedSeriesId] = useState<number | ''>('')
  const [engine, setEngine] = useState<'' | 'alass' | 'ffsubsync'>('')
  const [loading, setLoading] = useState(false)
  const [syncState, setSyncState] = useState<SyncState>(INITIAL_SYNC_STATE)

  useWebSocket({
    onSyncBatchProgress: (d) => {
      setSyncState({
        isRunning: true,
        current: d.current,
        total: d.total,
        completed: d.completed,
        failed: d.failed,
        filePath: d.file_path,
      })
      onProgress(d)
    },
    onSyncBatchComplete: (d) => {
      setSyncState((prev) => ({ ...prev, isRunning: false }))
      toast(t('bulk_sync.complete', { completed: d.completed, failed: d.failed }))
      onComplete(d)
    },
  })

  const handleStart = async () => {
    if (scope === 'series' && !selectedSeriesId) {
      toast(t('bulk_sync.select_series_first'), 'error')
      return
    }
    setLoading(true)
    try {
      const res = await autoSyncBulk(
        scope,
        scope === 'series' ? Number(selectedSeriesId) : undefined,
        engine || undefined,
        // One list holds one instance's titles: the picked series' instance, else the list's.
        (series.find((s) => s.id === selectedSeriesId) ?? series[0])?.instance ?? undefined,
      )
      setSyncState({ ...INITIAL_SYNC_STATE, isRunning: true, total: res.total_items })
      toast(t('bulk_sync.started', { count: res.total_items }))
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : t('bulk_sync.failed')
      toast(msg, 'error')
    } finally {
      setLoading(false)
    }
  }

  const pct = syncState.total > 0 ? Math.round((syncState.current / syncState.total) * 100) : 0

  return (
    <div
      className="rounded-lg p-4 space-y-3 bg-surface border border-border"
    >
      <div className="flex items-center gap-2">
        <RefreshCw size={14} className="text-accent" />
        <span className="text-sm font-semibold text-foreground">
          {t('bulk_sync.bulk_auto_sync')}
        </span>
        {syncState.isRunning && (
          <span
            className="text-[10px] px-1.5 py-0.5 rounded font-medium animate-pulse bg-accent-bg text-accent"
          >
            {t('bulk_sync.running')}
          </span>
        )}
      </div>

      {/* Controls */}
      {!syncState.isRunning && (
        <div className="flex flex-wrap items-center gap-2">
          {/* Scope */}
          <select
            value={scope}
            onChange={(e) => setScope(e.target.value as 'series' | 'library')}
            className="text-xs px-2 py-1.5 rounded cursor-pointer bg-page text-secondary border border-border"
          >
            <option value="library">{t('health_check_scope_entire')}</option>
            <option value="series">{t('health_check_scope_series')}</option>
          </select>

          {/* Series picker */}
          {scope === 'series' && (
            <select
              value={selectedSeriesId}
              onChange={(e) => setSelectedSeriesId(e.target.value === '' ? '' : Number(e.target.value))}
              className="text-xs px-2 py-1.5 rounded cursor-pointer max-w-[200px] bg-page text-secondary border border-border"
            >
              <option value="">{t('bulk_sync.select_series_option')}</option>
              {series.map((s) => (
                <option key={s.id} value={s.id}>{s.title}</option>
              ))}
            </select>
          )}

          {/* Engine override */}
          <select
            value={engine}
            onChange={(e) => setEngine(e.target.value as '' | 'alass' | 'ffsubsync')}
            className="text-xs px-2 py-1.5 rounded cursor-pointer bg-page text-secondary border border-border"
          >
            <option value="">{t('engine_default')}</option>
            <option value="alass">alass</option>
            <option value="ffsubsync">ffsubsync</option>
          </select>

          <button
            data-testid="library-bulk-sync-start"
            onClick={() => { void handleStart() }}
            disabled={loading || (scope === 'series' && !selectedSeriesId)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium text-white disabled:opacity-50 bg-accent"
          >
            {loading ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
            {t('bulk_sync.start_bulk_sync')}
          </button>
        </div>
      )}

      {/* Progress */}
      {syncState.isRunning && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs text-secondary">
            <span>
              {syncState.current}/{syncState.total} &nbsp;&mdash;&nbsp;
              <span className="text-success">{syncState.completed} {tText('texts.state.synced')}</span>
              {syncState.failed > 0 && (
                <> &nbsp;/&nbsp; <span className="text-error">{syncState.failed} {tText('texts.state.failed')}</span></>
              )}
            </span>
            <span className="font-mono">{pct}%</span>
          </div>
          <div
            className="h-2 rounded overflow-hidden bg-page"
          >
            <div
              className="h-full rounded transition-all duration-500 bg-accent"
              style={{ width: `${pct}%` }}
            />
          </div>
          {syncState.filePath && (
            <p
              className="text-[11px] truncate text-muted font-mono"
              title={syncState.filePath}
            >
              {syncState.filePath.replaceAll("\\", "/").split("/").slice(-2).join("/")}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

export function LibraryPage() {
  const { t } = useTranslation('library')
  // The Sonarr/Radarr instance to list lives in the URL (?sonarr=, ?radarr=) so a
  // reload keeps it. Ids repeat across instances (#69).
  const [searchParams, setSearchParams] = useSearchParams()
  const sonarrParam = searchParams.get('sonarr') || null
  const radarrParam = searchParams.get('radarr') || null
  const { data: library, isLoading, isError, refetch } = useLibrary({
    sonarrInstance: sonarrParam,
    radarrInstance: radarrParam,
  })
  const { data: instances } = useInstances()
  const hasInstanceChoice = (instances?.sonarr.length ?? 0) > 1 || (instances?.radarr.length ?? 0) > 1
  const { data: profiles } = useLanguageProfiles()
  const assignProfile = useAssignProfile()
  const bulkAssign = useBulkAssignProfile()
  const [activeTab, setActiveTab] = useState<Tab>('series')
  const [gridPage, setGridPage] = useState(1)
  const [searchQuery, setSearchQuery] = useState('')
  const [sortKey, setSortKey] = useState<SortKey>('title')
  const [sortDir, setSortDir] = useState<SortDir>('asc')
  const [showBulkSync, setShowBulkSync] = useState(false)
  const [selectedSeries, setSelectedSeries] = useState<Set<number>>(new Set())
  // The view picked on this browser wins; without one, Settings → General's
  // default applies ("list" is the table view). It was never read (#61 A19).
  const { data: config } = useConfig()
  const [localViewMode, setLocalViewMode] = useState<'table' | 'grid' | null>(
    () => localStorage.getItem('library_view_mode') as 'table' | 'grid' | null
  )
  const viewMode: 'table' | 'grid' =
    localViewMode ?? (strVal(config, 'default_library_view', 'grid') === 'list' ? 'table' : 'grid')
  const [activeChip, setActiveChip] = useState<LibraryChip>('all')
  const [profileFilter, setProfileFilter] = useState<string>('all')
  const navigate = useNavigate()

  const handleViewMode = (mode: 'table' | 'grid') => {
    setLocalViewMode(mode)
    localStorage.setItem('library_view_mode', mode)
  }

  const toggleSeries = useCallback((id: number) => {
    setSelectedSeries(prev => {
      const next = new Set(prev)
      if (next.has(id)) { next.delete(id) } else { next.add(id) }
      return next
    })
  }, [])

  const clearSelection = useCallback(() => setSelectedSeries(new Set()), [])

  // Sync batch callbacks (unused beyond triggering toast in BulkSyncPanel)
  const handleSyncProgress = useCallback((_d: SyncBatchProgress) => {}, [])
  const handleSyncComplete = useCallback((_d: SyncBatchComplete) => {}, [])

  const handleSort = useCallback((key: SortKey) => {
    if (sortKey === key) {
      setSortDir((d) => d === 'asc' ? 'desc' : 'asc')
    } else {
      setSortKey(key)
      setSortDir(key === 'missing' ? 'desc' : 'asc')
    }
    setGridPage(1)
  }, [sortKey])

  // Every listed title carries the instance its id belongs to (the effective one, so also
  // when the URL selects none): links and mutations use that, never the URL selection.
  const seriesInstance = useCallback(
    (seriesId: number | undefined) => library?.series.find((s) => s.id === seriesId)?.instance ?? undefined,
    [library],
  )

  const handleProfileChange = useCallback((seriesId: number, profileId: number) => {
    assignProfile.mutate({ type: 'series', arrId: seriesId, profileId, instance: seriesInstance(seriesId) })
  }, [assignProfile, seriesInstance])

  // Filter + sort
  const processedItems = useMemo(() => {
    const series = library?.series || []
    const movies = library?.movies || []
    let items: (SeriesInfo | MovieInfo)[] = activeTab === 'series' ? [...series] : [...movies]

    // Search filter
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase()
      items = items.filter((item) => item.title.toLowerCase().includes(q))
    }

    // Chip filter
    if (activeTab === 'series' && activeChip !== 'all') {
      items = items.filter((item) => matchesSeriesChip(item as SeriesInfo, activeChip))
    }

    // Profile filter (series only)
    if (activeTab === 'series' && profileFilter !== 'all') {
      items = items.filter((item) => (item as SeriesInfo).profile_name === profileFilter)
    }

    // Sort
    items.sort((a, b) => {
      let cmp = 0
      if (sortKey === 'title') {
        cmp = a.title.localeCompare(b.title)
      } else if (sortKey === 'missing' && activeTab === 'series') {
        cmp = ((a as SeriesInfo).missing_count ?? 0) - ((b as SeriesInfo).missing_count ?? 0)
      } else if (sortKey === 'episodes' && activeTab === 'series') {
        const aPct = (a as SeriesInfo).episodes > 0
          ? (a as SeriesInfo).episodes_with_files / (a as SeriesInfo).episodes
          : 0
        const bPct = (b as SeriesInfo).episodes > 0
          ? (b as SeriesInfo).episodes_with_files / (b as SeriesInfo).episodes
          : 0
        cmp = aPct - bPct
      }
      return sortDir === 'asc' ? cmp : -cmp
    })

    return items
  }, [library, activeTab, searchQuery, sortKey, sortDir, activeChip, profileFilter])

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 size={28} className="animate-spin text-accent" />
      </div>
    )
  }

  if (isError) {
    return (
      <div className="space-y-5">
        <h1>{t('title')}</h1>
        <div className="rounded-lg p-8 text-center bg-surface border border-border">
          <h2 className="text-base font-semibold mb-2">{t('load_failed')}</h2>
          <button
            onClick={() => refetch()}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium text-white hover:opacity-90 bg-accent"
          >
            <Loader2 size={14} className={isLoading ? 'animate-spin' : 'hidden'} />
            {t('retry_load')}
          </button>
        </div>
      </div>
    )
  }

  const series = library?.series || []
  const movies = library?.movies || []
  // One list holds one instance's titles, so the selected ones share their instance.
  const selectedInstance = seriesInstance([...selectedSeries][0])
  const isEmpty = series.length === 0 && movies.length === 0

  // Grid pagination
  const GRID_PAGE_SIZE = 25
  const gridTotalPages = Math.ceil(processedItems.length / GRID_PAGE_SIZE)
  const gridCurrentPage = Math.min(gridPage, gridTotalPages || 1)
  const gridItems = processedItems.slice(
    (gridCurrentPage - 1) * GRID_PAGE_SIZE,
    gridCurrentPage * GRID_PAGE_SIZE,
  )

  // Reset page on tab change
  const handleTabChange = (tab: Tab) => {
    setActiveTab(tab)
    setGridPage(1)
    setSearchQuery('')
    setActiveChip('all')
    setSelectedSeries(new Set())
  }

  const handleInstanceChange = (key: 'sonarr' | 'radarr', instance: string | null) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (instance) next.set(key, instance)
      else next.delete(key)
      return next
    })
    setGridPage(1)
    setSelectedSeries(new Set())
  }

  const instanceSwitches = (
    <>
      <InstanceSwitch kind="sonarr" value={sonarrParam} onChange={(v) => handleInstanceChange('sonarr', v)} />
      <InstanceSwitch kind="radarr" value={radarrParam} onChange={(v) => handleInstanceChange('radarr', v)} />
    </>
  )

  const handleRowClick = (id: number) => {
    // A title opens with the instance its id belongs to.
    const title = (activeTab === 'series' ? series : movies).find((x) => x.id === id)
    const instance = title?.instance
    const query = instance ? `?instance=${encodeURIComponent(instance)}` : ''
    if (activeTab === 'series') {
      navigate(`/library/series/${id}${query}`)
    } else {
      navigate(`/movies/${id}${query}`)
    }
  }

  if (isEmpty) {
    return (
      <div className="space-y-5">
        <h1>{t('title')}</h1>
        {hasInstanceChoice && (
          <div className="flex flex-wrap items-center gap-3">{instanceSwitches}</div>
        )}
        <div
          className="rounded-lg p-8 text-center bg-surface border border-border"
        >
          <div
            className="w-12 h-12 rounded-lg mx-auto mb-4 flex items-center justify-center bg-accent-subtle"
          >
            <Tv size={24} className="text-muted" />
          </div>
          <h2 className="text-base font-semibold mb-2">{t('empty.title')}</h2>
          <p className="text-sm mb-4 text-secondary">
            {t('empty.message')}
          </p>
          <button
            onClick={() => navigate('/settings')}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium text-white hover:opacity-90 bg-accent"
          >
            <Settings size={14} />
            {t('empty.go_to_settings')}
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-4">
        <h1>{t('title')}</h1>
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-3">
          <button className="text-sm text-accent" onClick={()=>navigate("/repair/analysis?"+searchParams.toString())}>{t("common:studio.qaLibrary")}</button>
          {/* Search Input */}
          <div className="relative">
            <Search
              size={14}
              className="absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none text-muted"
            />
            <input
              data-testid="library-search"
              type="text"
              value={searchQuery}
              onChange={(e) => { setSearchQuery(e.target.value); setGridPage(1) }}
              placeholder={t('search_placeholder')}
              className="pl-8 pr-3 py-1.5 rounded-md text-xs w-48 focus:outline-none transition-all bg-surface border border-border text-foreground"
            />
          </div>
          {/* Tabs */}
          <div className="flex gap-1.5">
            <button
              data-testid="tab-series"
              onClick={() => handleTabChange('series')}
              className="flex items-center gap-2 px-3 py-1.5 rounded-md text-xs font-medium transition-all duration-150"
              style={{
                backgroundColor: activeTab === 'series' ? 'var(--accent-bg)' : 'var(--bg-surface)',
                color: activeTab === 'series' ? 'var(--accent)' : 'var(--text-secondary)',
                border: `1px solid ${activeTab === 'series' ? 'var(--accent-dim)' : 'var(--border)'}`,
              }}
            >
              <Tv size={12} />
              {t('series_tab', { count: series.length })}
            </button>
            <button
              data-testid="tab-movies"
              onClick={() => handleTabChange('movies')}
              className="flex items-center gap-2 px-3 py-1.5 rounded-md text-xs font-medium transition-all duration-150"
              style={{
                backgroundColor: activeTab === 'movies' ? 'var(--accent-bg)' : 'var(--bg-surface)',
                color: activeTab === 'movies' ? 'var(--accent)' : 'var(--text-secondary)',
                border: `1px solid ${activeTab === 'movies' ? 'var(--accent-dim)' : 'var(--border)'}`,
              }}
            >
              <Film size={12} />
              {t('movies_tab', { count: movies.length })}
            </button>
          </div>

          {/* Sonarr/Radarr instance — only when more than one is configured */}
          {activeTab === 'series' ? (
            <InstanceSwitch kind="sonarr" value={sonarrParam} onChange={(v) => handleInstanceChange('sonarr', v)} />
          ) : (
            <InstanceSwitch kind="radarr" value={radarrParam} onChange={(v) => handleInstanceChange('radarr', v)} />
          )}

          {/* Profile filter (series only) */}
          {activeTab === 'series' && profiles && profiles.length > 0 && (
            <select
              value={profileFilter}
              onChange={(e) => { setProfileFilter(e.target.value); setGridPage(1) }}
              className="px-2 py-1.5 rounded-md text-xs bg-surface border border-border text-secondary"
            >
              <option value="all">{t('filter_profile_all')}</option>
              {profiles.map((p) => (
                <option key={p.id} value={p.name}>{p.name}</option>
              ))}
            </select>
          )}

          {/* Filter Preset Menu */}
          {activeTab === 'series' && (
            <FilterPresetMenu
              scope="library"
              activeFilters={[
                ...(activeChip !== 'all' ? [{ key: 'status', op: 'eq', value: activeChip }] : []),
                ...(profileFilter !== 'all' ? [{ key: 'profile', op: 'eq', value: profileFilter }] : []),
              ]}
              onPresetLoad={(conditions: FilterGroup) => {
                if (conditions.logic === 'AND') {
                  conditions.conditions.forEach((cond) => {
                    if ('field' in cond && 'value' in cond) {
                      if (cond.field === 'status') setActiveChip(String(cond.value) as LibraryChip)
                      if (cond.field === 'profile') setProfileFilter(String(cond.value))
                    }
                  })
                }
              }}
            />
          )}

          {/* View toggle */}
          <div
            className="flex rounded-md overflow-hidden border border-border"
          >
            <button
              data-testid="library-view-table"
              onClick={() => handleViewMode('table')}
              className="px-2.5 py-1.5 transition-colors"
              style={{
                backgroundColor: viewMode === 'table' ? 'var(--accent-bg)' : 'var(--bg-surface)',
                color: viewMode === 'table' ? 'var(--accent)' : 'var(--text-muted)',
              }}
              title={t('view_table')}
            >
              <List size={14} />
            </button>
            <button
              data-testid="library-view-grid"
              onClick={() => handleViewMode('grid')}
              className="px-2.5 py-1.5 transition-colors"
              style={{
                backgroundColor: viewMode === 'grid' ? 'var(--accent-bg)' : 'var(--bg-surface)',
                color: viewMode === 'grid' ? 'var(--accent)' : 'var(--text-muted)',
                borderLeft: '1px solid var(--border)',
              }}
              title={t('view_grid')}
            >
              <LayoutGrid size={14} />
            </button>
          </div>

          {/* Bulk Sync toggle */}
          <button
            data-testid="library-bulk-sync-toggle"
            onClick={() => setShowBulkSync((v) => !v)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-all duration-150"
            style={{
              backgroundColor: showBulkSync ? 'var(--accent-bg)' : 'var(--bg-surface)',
              color: showBulkSync ? 'var(--accent)' : 'var(--text-secondary)',
              border: `1px solid ${showBulkSync ? 'var(--accent-dim)' : 'var(--border)'}`,
            }}
          >
            {showBulkSync ? <X size={12} /> : <RefreshCw size={12} />}
            {t('bulk_sync.auto_sync')}
          </button>
        </div>
      </div>

      {/* Filter chips row (series only) */}
      {activeTab === 'series' && (
        <FilterChips
          chips={[
            { id: 'all', label: t('filter_status_all') },
            { id: 'missing', label: t('filter_status_missing') },
            { id: 'low_score', label: t('filter_chip_low_score', 'Low Score') },
            { id: 'anime', label: t('filter_chip_anime', 'Anime') },
            { id: 'complete', label: t('filter_status_complete') },
          ]}
          activeChip={activeChip}
          onChange={(id) => { setActiveChip(id as LibraryChip); setGridPage(1) }}
        />
      )}

      {/* Bulk Sync Panel */}
      {showBulkSync && (
        <BulkSyncPanel
          series={library?.series || []}
          onProgress={handleSyncProgress}
          onComplete={handleSyncComplete}
        />
      )}

      {processedItems.length === 0 ? (
        <div
          className="rounded-lg p-8 text-center bg-surface border border-border"
        >
          <p className="text-sm text-secondary">
            {searchQuery
              ? t('no_results', { query: searchQuery })
              : t('no_items', { type: activeTab, source: activeTab === 'series' ? 'Sonarr' : 'Radarr' })}
          </p>
        </div>
      ) : (
        <>
          {activeTab === 'series' && selectedSeries.size > 0 && (
            <div
              data-testid="library-bulk-toolbar"
              className="flex items-center gap-3 px-4 py-2 rounded-lg mb-3 bg-elevated border border-accent-dim"
            >
              <span className="text-xs font-medium text-accent">
                {t('bulk.selected', '{{count}} ausgewählt', { count: selectedSeries.size })}
              </span>
              <button
                onClick={async () => {
                  try {
                    const result = await startSeriesBatchSearch([...selectedSeries], selectedInstance)
                    if (result?.total_items === 0) toast(t('bulk.batch_search_empty'), 'info')
                    else toast(t('bulk.batch_search_queued'))
                    clearSelection()
                  } catch (err) {
                    const msg = err instanceof Error ? err.message : t('bulk.batch_search_failed')
                    toast(msg, 'error')
                  }
                }}
                className="px-3 py-1.5 rounded text-xs font-medium bg-accent-bg text-accent border border-accent-dim"
              >
                {t('bulk.search_all_missing')}
              </button>
              {profiles && profiles.length > 0 && (
                <select
                  data-testid="library-bulk-profile-select"
                  value=""
                  onChange={(e) => {
                    const profileId = Number(e.target.value)
                    if (!Number.isFinite(profileId) || profileId === 0) return
                    bulkAssign.mutate(
                      { type: 'series', arrIds: Array.from(selectedSeries), profileId, instance: selectedInstance },
                      {
                        onSuccess: (result) => {
                          clearSelection()
                          if (result.failed.length > 0) {
                            toast(t('bulk.profiles_assigned_partial', { assigned: result.assigned, failed: result.failed.length }), 'error')
                          } else {
                            toast(t('bulk.profiles_assigned', { count: result.assigned }))
                          }
                        },
                      },
                    )
                  }}
                  disabled={bulkAssign.isPending}
                  className="px-2 py-1.5 rounded text-xs cursor-pointer bg-page border border-border text-secondary"
                >
                  <option value="">{t('bulk.set_profile', 'Profil setzen…')}</option>
                  {profiles.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}{p.is_default ? ' ★' : ''}
                    </option>
                  ))}
                </select>
              )}
              <button
                data-testid="library-bulk-clear"
                onClick={clearSelection}
                className="ml-auto px-2 py-1 rounded text-xs text-muted hover:text-accent"
              >
                {t('bulk.clear', 'Auswahl aufheben')}
              </button>
            </div>
          )}
          {viewMode === 'grid' ? (
            <>
              <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(145px, 1fr))' }}>
                {gridItems.map((item, i) => (
                  <LibraryCard
                    key={item.id}
                    item={item}
                    onClick={() => handleRowClick(item.id)}
                    style={{ animationDelay: `${Math.min(i * 30, 300)}ms` }}
                    selected={activeTab === 'series' ? selectedSeries.has(item.id) : undefined}
                    onToggleSelected={activeTab === 'series' ? () => toggleSeries(item.id) : undefined}
                  />
                ))}
              </div>
              {gridTotalPages > 1 && (
                <Pagination
                  page={gridCurrentPage}
                  totalPages={gridTotalPages}
                  total={processedItems.length}
                  pageSize={GRID_PAGE_SIZE}
                  onPageChange={setGridPage}
                  t={t}
                />
              )}
            </>
          ) : (
            <VirtualLibraryTable
              key={activeTab}
              items={processedItems}
              type={activeTab}
              profiles={profiles || []}
              onRowClick={handleRowClick}
              onProfileChange={handleProfileChange}
              sortKey={sortKey}
              sortDir={sortDir}
              onSort={handleSort}
              t={t}
              selectedSeries={selectedSeries}
              onToggleSeries={toggleSeries}
              onSelectAll={() => setSelectedSeries(new Set(processedItems.map((s) => s.id)))}
              onClearSelection={clearSelection}
            />
          )}
        </>
      )}
    </div>
  )
}
