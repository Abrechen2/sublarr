import { useState, useMemo, useCallback, memo } from 'react'
import { useTranslation } from 'react-i18next'
import { useQueryClient } from '@tanstack/react-query'
import { useHistory, useHistoryStats, useAddToBlacklist } from '@/hooks/useApi'
import { deleteSubtitles } from '@/api/client'
import { rollbackHistoryEntry } from '@/api/system/history'
import { formatRelativeTime, formatProviderName, parseMediaTitle } from '@/lib/utils'
import { toast } from '@/components/shared/Toast'
import {
  Clock, Download, ChevronLeft, ChevronRight, Ban, Eye, GitCompare,
  CheckSquare, Square, MinusSquare, X, RotateCcw, ArrowUpCircle, ListTree,
} from 'lucide-react'
import SubtitleEditorModal from '@/components/editor/SubtitleEditorModal'
import { ScoreBreakdown } from '@/components/shared/ScoreBreakdown'
import { SourceBadge, SyncedBadge } from '@/components/shared/SubtitleBadges'
import { DecisionLogModal } from '@/components/activity/DecisionLogModal'
import { AIQualityBadge } from '@/components/shared/AIQualityBadge'
import type { AIQualityInfo } from '@/types/system'
import { FilterBar } from '@/components/filters/FilterBar'
import type { FilterDef, ActiveFilter } from '@/components/filters/FilterBar'
import { BatchActionBar } from '@/components/batch/BatchActionBar'
import { useSelectionStore } from '@/stores/selectionStore'
import type { FilterCondition } from '@/lib/types'
import i18n from '@/i18n'

const PROVIDER_FILTERS = ['all', 'animetosho', 'jimaku', 'opensubtitles', 'subdl'] as const

const SCOPE = 'history' as const

type HistoryEntry = {
  id: number
  file_path: string
  provider_name: string
  language: string
  format: string
  score: number
  score_breakdown?: Record<string, number> | null
  source?: string | null
  synced?: boolean
  sync_engine?: string
  downloaded_at: string | null
  subtitle_id?: string
  upgraded_from_id?: number | null
  previous_score?: number | null
  previous_format?: string | null
  has_decision_log?: boolean
  ai_quality?: AIQualityInfo | null
}

/** "Why does this entry exist" badge: upgrade (with score delta) vs. plain download. */
function ReasonBadge({ entry, t }: { entry: HistoryEntry; t: (key: string, opts?: Record<string, unknown>) => string }) {
  if (entry.upgraded_from_id) {
    const delta = entry.previous_score != null ? entry.score - entry.previous_score : null
    const formatChange = entry.previous_format && entry.previous_format !== entry.format
      ? `${entry.previous_format}→${entry.format}`.toUpperCase()
      : null
    const parts = [formatChange, delta != null ? `${delta >= 0 ? '+' : ''}${delta}` : null].filter(Boolean)
    return (
      <span
        className="inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-bold"
        style={{ backgroundColor: 'var(--accent-bg)', color: 'var(--accent)', fontFamily: 'var(--font-mono)' }}
        title={t('history.reason_upgrade_tooltip')}
      >
        <ArrowUpCircle size={10} />
        {t('history.reason_upgrade')}{parts.length ? ` ${parts.join(' ')}` : ''}
      </span>
    )
  }
  return (
    <span
      className="text-[10px] px-1.5 py-0.5 rounded font-medium"
      style={{ backgroundColor: 'var(--bg-primary)', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}
    >
      {entry.source === 'manual' ? t('history.reason_manual')
        : entry.source === 'whisper' ? t('history.reason_whisper')
        : entry.source === 'machine_translation' ? t('history.reason_mt')
        : t('history.reason_new')}
    </span>
  )
}

const HistoryTableRow = memo(function HistoryTableRow({
  entry,
  selected,
  index,
  visibleIds: _visibleIds,
  onToggle,
  onPreview,
  onDiff,
  onBlacklist,
  onRollback,
  onDecision,
  isBlacklistPending,
  t,
}: {
  entry: HistoryEntry
  selected: boolean
  index: number
  visibleIds: number[]
  onToggle: (itemId: number, idx: number, shiftKey: boolean) => void
  onPreview: (path: string) => void
  onDiff: (path: string) => void
  onBlacklist: (entry: HistoryEntry) => void
  onRollback: (entry: HistoryEntry) => void
  onDecision: (entry: HistoryEntry) => void
  isBlacklistPending: boolean
  t: (key: string, opts?: Record<string, unknown>) => string
}) {
  return (
    <tr
      className="transition-colors duration-100"
      style={{ borderBottom: '1px solid var(--border)' }}
      onMouseEnter={(e) => (e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)')}
      onMouseLeave={(e) => (e.currentTarget.style.backgroundColor = 'transparent')}
    >
      <td className="px-3 py-2.5 w-8">
        <button
          onClick={(e) => onToggle(entry.id, index, e.shiftKey)}
          className="p-0.5"
          style={{ color: 'var(--text-muted)' }}
        >
          {selected ? (
            <CheckSquare size={14} style={{ color: 'var(--accent)' }} />
          ) : (
            <Square size={14} />
          )}
        </button>
      </td>
      <td className="px-4 py-2.5" title={entry.file_path}>
        {(() => {
          const media = parseMediaTitle(entry.file_path)
          return (
            <div className="min-w-0">
              <div className="font-medium text-sm truncate max-w-xs" style={{ color: 'var(--text-primary)' }}>
                {media.title}
              </div>
              {media.episodeCode && (
                <div
                  className="text-[11px] truncate max-w-xs mt-0.5"
                  style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}
                >
                  {media.episodeCode}{media.episodeTitle ? ` · ${media.episodeTitle}` : ''}
                </div>
              )}
            </div>
          )
        })()}
      </td>
      <td className="px-3 py-2.5">
        <span className="text-xs font-medium capitalize" style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
          {formatProviderName(entry.provider_name)}
        </span>
      </td>
      <td className="px-3 py-2.5">
        <span className="text-xs uppercase" style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
          {entry.language}
        </span>
      </td>
      <td className="px-3 py-2.5">
        <span className="inline-flex items-center gap-1.5">
          <span
            className="text-[10px] px-1.5 py-0.5 rounded uppercase font-bold"
            style={{
              backgroundColor: entry.format === 'ass' ? 'var(--success)18' : 'var(--bg-primary)',
              color: entry.format === 'ass' ? 'var(--success)' : 'var(--text-secondary)',
              fontFamily: 'var(--font-mono)',
            }}
          >
            {entry.format || '?'}
          </span>
          <SourceBadge source={entry.source} />
          {entry.synced && <SyncedBadge engine={entry.sync_engine} />}
          <AIQualityBadge quality={entry.ai_quality} />
        </span>
      </td>
      <td className="px-3 py-2.5 hidden lg:table-cell">
        <ReasonBadge entry={entry} t={t} />
      </td>
      <td className="px-3 py-2.5 hidden sm:table-cell">
        <ScoreBreakdown score={entry.score} breakdown={entry.score_breakdown ?? {}} />
      </td>
      <td
        className="px-3 py-2.5 text-xs tabular-nums hidden md:table-cell"
        style={{ color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}
      >
        {entry.downloaded_at ? formatRelativeTime(entry.downloaded_at) : ''}
      </td>
      <td className="px-4 py-2.5 text-right">
        <div className="flex items-center justify-end gap-1">
          {entry.format && entry.language && entry.file_path && (
            <>
              <button
                onClick={() => {
                  const lastDot = entry.file_path.lastIndexOf('.')
                  const base = lastDot > 0 ? entry.file_path.substring(0, lastDot) : entry.file_path
                  onPreview(`${base}.${entry.language}.${entry.format}`)
                }}
                className="p-1 rounded transition-colors duration-150"
                title={t('history.preview_subtitle')}
                style={{ color: 'var(--text-muted)' }}
                onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
                onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
              >
                <Eye size={14} />
              </button>
              <button
                onClick={() => {
                  const lastDot = entry.file_path.lastIndexOf('.')
                  const base = lastDot > 0 ? entry.file_path.substring(0, lastDot) : entry.file_path
                  onDiff(`${base}.${entry.language}.${entry.format}`)
                }}
                className="p-1 rounded transition-colors duration-150"
                title={t('history.view_diff')}
                style={{ color: 'var(--text-muted)' }}
                onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
                onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
              >
                <GitCompare size={14} />
              </button>
            </>
          )}
          {entry.has_decision_log && (
            <button
              onClick={() => onDecision(entry)}
              className="p-1 rounded transition-colors duration-150"
              title={t('decision.action_title')}
              style={{ color: 'var(--text-muted)' }}
              onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
              onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
            >
              <ListTree size={14} />
            </button>
          )}
          <button
            onClick={() => onRollback(entry)}
            className="p-1 rounded transition-colors duration-150"
            title={t('history.rollback')}
            style={{ color: 'var(--text-muted)' }}
            onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--warning)')}
            onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
          >
            <RotateCcw size={14} />
          </button>
          <button
            onClick={() => onBlacklist(entry)}
            disabled={isBlacklistPending}
            className="p-1 rounded transition-colors duration-150"
            title={t('history.add_to_blacklist')}
            style={{ color: 'var(--text-muted)' }}
            onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--error)')}
            onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
          >
            <Ban size={14} />
          </button>
        </div>
      </td>
    </tr>
  )
})

const HISTORY_FILTERS: FilterDef[] = [
  { key: 'provider', label: 'Provider', type: 'select' as const, options: [
    { value: 'animetosho', label: 'AnimeTosho' },
    { value: 'jimaku',     label: 'Jimaku' },
    { value: 'opensubtitles', label: 'OpenSubtitles' },
    { value: 'subdl',      label: 'SubDL' },
  ]},
  { key: 'format', label: 'Format', type: 'select' as const, options: [
    { value: 'ass', label: 'ASS' },
    { value: 'srt', label: 'SRT' },
  ]},
  { key: 'language', get label() { return i18n.t('common:texts.history.language') }, type: 'text' as const },
  { key: 'file_path', get label() { return i18n.t('common:texts.history.filePath') }, type: 'text' as const },
]

function SummaryCard({ icon: Icon, label, value, color }: {
  icon: typeof Clock
  label: string
  value: number | string
  color: string
}) {
  return (
    <div
      className="min-w-0 rounded-lg p-3 sm:p-4 flex items-center gap-3"
      style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}
    >
      <div className="p-2 rounded-lg shrink-0" style={{ backgroundColor: `${color}12` }}>
        <Icon size={18} style={{ color }} />
      </div>
      <div className="min-w-0">
        <div className="text-lg font-bold tabular-nums truncate" style={{ fontFamily: 'var(--font-mono)' }}>
          {value}
        </div>
        <div className="text-xs truncate" style={{ color: 'var(--text-secondary)' }} title={label}>{label}</div>
      </div>
    </div>
  )
}

export function HistoryPage() {
  const { t } = useTranslation('activity')
  const { t: tc } = useTranslation('common')
  const [page, setPage] = useState(1)
  const [providerFilter, setProviderFilter] = useState<string | undefined>()
  const [languageFilter, setLanguageFilter] = useState<string | undefined>()
  const [editorFilePath, setEditorFilePath] = useState<string | null>(null)
  const [editorMode, setEditorMode] = useState<'preview' | 'edit' | 'diff'>('preview')
  const [activeFilters, setActiveFilters] = useState<ActiveFilter[]>([])
  const [blacklistConfirm, setBlacklistConfirm] = useState<HistoryEntry | null>(null)
  const [blacklistAlsoDelete, setBlacklistAlsoDelete] = useState(false)
  const [rollbackConfirm, setRollbackConfirm] = useState<HistoryEntry | null>(null)
  const [rollbackPending, setRollbackPending] = useState(false)
  const [decisionEntry, setDecisionEntry] = useState<HistoryEntry | null>(null)
  const queryClient = useQueryClient()

  // Zustand selection store: subscribe only to this scope to avoid re-renders from other pages
  const scopeSelections = useSelectionStore((s) => s.selections[SCOPE])
  const toggleItem = useSelectionStore((s) => s.toggleItem)
  const selectAll = useSelectionStore((s) => s.selectAll)
  const clearSelection = useSelectionStore((s) => s.clearSelection)
  const isSelected = useCallback((id: number) => (scopeSelections ?? new Set()).has(id), [scopeSelections])

  const { data: history, isLoading } = useHistory(page, 50, providerFilter, languageFilter)
  const { data: stats } = useHistoryStats()
  const addBlacklist = useAddToBlacklist()

  const topProvider = stats?.by_provider
    ? Object.entries(stats.by_provider).sort((a, b) => b[1] - a[1])[0]?.[0] ?? '-'
    : '-'

  // Client-side filtering by format and file_path from FilterBar
  const filteredData = useMemo(() => {
    let data = history?.data
    if (!data) return data
    const formatFilter = activeFilters.find(f => f.key === 'format')?.value
    if (formatFilter) {
      data = data.filter((entry) => entry.format === formatFilter)
    }
    const pathFilter = activeFilters.find(f => f.key === 'file_path')?.value
    if (pathFilter) {
      const q = pathFilter.toLowerCase()
      data = data.filter((entry) => entry.file_path.toLowerCase().includes(q))
    }
    return data
  }, [history?.data, activeFilters])

  // Visible IDs for selection
  const visibleIds = useMemo(() => filteredData?.map((d) => d.id) ?? [], [filteredData])
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => isSelected(id))
  const someSelected = visibleIds.some((id) => isSelected(id))

  const toggleSelectAll = useCallback(() => {
    if (allSelected) {
      clearSelection(SCOPE)
    } else {
      selectAll(SCOPE, visibleIds)
    }
  }, [allSelected, visibleIds, clearSelection, selectAll])

  const onToggleSelection = useCallback((itemId: number, idx: number, shiftKey: boolean) => {
    toggleItem(SCOPE, itemId, idx, shiftKey, visibleIds)
  }, [toggleItem, visibleIds])

  const onPreviewPath = useCallback((path: string) => {
    setEditorFilePath(path)
    setEditorMode('preview')
  }, [])

  const onDiffPath = useCallback((path: string) => {
    setEditorFilePath(path)
    setEditorMode('diff')
  }, [])

  const onBlacklistEntry = useCallback((entry: HistoryEntry) => {
    setBlacklistAlsoDelete(false)
    setBlacklistConfirm(entry)
  }, [])

  const onRollbackEntry = useCallback((entry: HistoryEntry) => {
    setRollbackConfirm(entry)
  }, [])

  const handleRollbackConfirm = useCallback(async () => {
    if (!rollbackConfirm) return
    const entry = rollbackConfirm
    setRollbackConfirm(null)
    setRollbackPending(true)
    try {
      await rollbackHistoryEntry(entry.id)
      queryClient.invalidateQueries({ queryKey: ['history'] })
      toast(t('history.rollback_success'), 'success')
    } catch (err) {
      const detail = (err as { response?: { data?: { error?: string } } })?.response?.data?.error
      toast(detail ?? t('history.rollback_failed'), 'error')
    } finally {
      setRollbackPending(false)
    }
  }, [rollbackConfirm, queryClient, t])

  const onDecisionEntry = useCallback((entry: HistoryEntry) => {
    setDecisionEntry(entry)
  }, [])


  const handleBlacklistConfirm = useCallback(async () => {
    if (!blacklistConfirm) return
    const entry = blacklistConfirm
    setBlacklistConfirm(null)
    try {
      await addBlacklist.mutateAsync({
        provider_name: entry.provider_name,
        subtitle_id: entry.subtitle_id ?? '',
        language: entry.language,
        file_path: entry.file_path,
        reason: t('history.blacklisted_from_history'),
      })
      if (blacklistAlsoDelete && entry.format) {
        const lastDot = entry.file_path.lastIndexOf('.')
        const base = lastDot > 0 ? entry.file_path.substring(0, lastDot) : entry.file_path
        const subtitlePath = `${base}.${entry.language}.${entry.format}`
        await deleteSubtitles([subtitlePath])
        queryClient.invalidateQueries({ queryKey: ['history'] })
        void queryClient.invalidateQueries({ queryKey: ['trash'] })
        void queryClient.invalidateQueries({ queryKey: ['activity'] })
        toast(t('history.deleted_and_blacklisted'), 'success')
      } else {
        toast(t('history.blacklisted_success'), 'success')
      }
    } catch {
      toast(t('history.blacklisted_from_history'), 'error')
    }
  }, [blacklistConfirm, blacklistAlsoDelete, addBlacklist, t, queryClient])

  const handleFiltersChange = useCallback((filters: ActiveFilter[]) => {
    setActiveFilters(filters)
    setPage(1)
    // Sync provider and language filters to API query params
    const providerVal = filters.find(f => f.key === 'provider')?.value
    setProviderFilter(providerVal)
    const langVal = filters.find(f => f.key === 'language')?.value
    setLanguageFilter(langVal)
  }, [])

  return (
    <div className="space-y-5">
      {/* Header */}
      <div>
        <h1>{t('history.title')}</h1>
        <p className="text-sm mt-1" style={{ color: 'var(--text-secondary)' }}>
          {t('history.subtitle')}
        </p>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <SummaryCard icon={Download} label={t('history.total_downloads')} value={stats?.total_downloads ?? 0} color="var(--accent)" />
        <SummaryCard icon={Clock} label={t('history.last_24h')} value={stats?.last_24h ?? 0} color="var(--success)" />
        <SummaryCard icon={Clock} label={t('history.last_7d')} value={stats?.last_7d ?? 0} color="var(--warning)" />
        <SummaryCard icon={Download} label={t('history.top_provider')} value={topProvider === '-' ? '-' : formatProviderName(topProvider)} color="var(--text-secondary)" />
      </div>

      {/* Provider Filter Buttons */}
      <div className="flex flex-wrap items-center gap-1.5">
        {PROVIDER_FILTERS.map((p) => {
          const isActive = (p === 'all' && !providerFilter) || providerFilter === p
          return (
            <button
              key={p}
              onClick={() => {
                setProviderFilter(p === 'all' ? undefined : p)
                setPage(1)
                // Sync to FilterBar activeFilters
                if (p === 'all') {
                  setActiveFilters(prev => prev.filter(f => f.key !== 'provider'))
                } else {
                  setActiveFilters(prev => {
                    const without = prev.filter(f => f.key !== 'provider')
                    return [...without, { key: 'provider', op: 'eq' as const, value: p, label: 'Provider' }]
                  })
                }
              }}
              className="px-3 py-1.5 rounded-md text-xs font-medium transition-all duration-150"
              style={{
                backgroundColor: isActive ? 'var(--accent-bg)' : 'var(--bg-surface)',
                color: isActive ? 'var(--accent)' : 'var(--text-secondary)',
                border: `1px solid ${isActive ? 'var(--accent-dim)' : 'var(--border)'}`,
              }}
            >
              {p === 'all' ? t('history.all_providers') : formatProviderName(p)}
            </button>
          )
        })}
      </div>

      {/* FilterBar */}
      <FilterBar
        scope={SCOPE}
        filters={HISTORY_FILTERS}
        activeFilters={activeFilters}
        onFiltersChange={handleFiltersChange}
        onPresetLoad={(conditions) => {
          if (conditions.logic === 'AND') {
            const filters = conditions.conditions
              .filter((c): c is FilterCondition => 'field' in c)
              .map((c) => {
                const def = HISTORY_FILTERS.find(f => f.key === c.field)
                return { key: c.field, op: c.op, value: String(c.value), label: def?.label ?? c.field }
              })
            handleFiltersChange(filters)
          }
        }}
      />

      {/* Table */}
      <div
        className="rounded-lg overflow-hidden"
        style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}
      >
        <div className="overflow-x-auto">
          <table className="w-full min-w-[600px]">
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border)' }}>
                <th scope="col" className="text-left px-3 py-2.5 w-8">
                  <button onClick={toggleSelectAll} className="p-0.5" style={{ color: 'var(--text-muted)' }}>
                    {allSelected ? (
                      <CheckSquare size={14} style={{ color: 'var(--accent)' }} />
                    ) : someSelected ? (
                      <MinusSquare size={14} style={{ color: 'var(--accent)' }} />
                    ) : (
                      <Square size={14} />
                    )}
                  </button>
                </th>
                <th scope="col" className="text-left text-[11px] font-semibold uppercase tracking-wider px-4 py-2.5" style={{ color: 'var(--text-muted)' }}>{t('history.table.content')}</th>
                <th scope="col" className="text-left text-[11px] font-semibold uppercase tracking-wider px-3 py-2.5" style={{ color: 'var(--text-muted)' }}>{t('history.table.provider')}</th>
                <th scope="col" className="text-left text-[11px] font-semibold uppercase tracking-wider px-3 py-2.5" style={{ color: 'var(--text-muted)' }}>{t('history.table.lang')}</th>
                <th scope="col" className="text-left text-[11px] font-semibold uppercase tracking-wider px-3 py-2.5" style={{ color: 'var(--text-muted)' }}>{t('history.table.format')}</th>
                <th scope="col" className="text-left text-[11px] font-semibold uppercase tracking-wider px-3 py-2.5 hidden lg:table-cell" style={{ color: 'var(--text-muted)' }}>{t('history.table.reason')}</th>
                <th scope="col" className="text-left text-[11px] font-semibold uppercase tracking-wider px-3 py-2.5 hidden sm:table-cell" style={{ color: 'var(--text-muted)' }}>{t('history.table.score')}</th>
                <th scope="col" className="text-left text-[11px] font-semibold uppercase tracking-wider px-3 py-2.5 hidden md:table-cell" style={{ color: 'var(--text-muted)' }}>{t('history.table.date')}</th>
                <th scope="col" className="text-right text-[11px] font-semibold uppercase tracking-wider px-4 py-2.5" style={{ color: 'var(--text-muted)' }}>{t('history.table.actions')}</th>
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                Array.from({ length: 5 }).map((_, i) => (
                  <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                    <td className="px-3 py-3"><div className="skeleton h-4 w-4 rounded" /></td>
                    <td className="px-4 py-3"><div className="skeleton h-4 w-48 rounded" /></td>
                    <td className="px-3 py-3"><div className="skeleton h-4 w-20 rounded" /></td>
                    <td className="px-3 py-3"><div className="skeleton h-4 w-8 rounded" /></td>
                    <td className="px-3 py-3"><div className="skeleton h-4 w-10 rounded" /></td>
                    <td className="px-3 py-3 hidden lg:table-cell"><div className="skeleton h-4 w-14 rounded" /></td>
                    <td className="px-3 py-3 hidden sm:table-cell"><div className="skeleton h-4 w-8 rounded" /></td>
                    <td className="px-3 py-3 hidden md:table-cell"><div className="skeleton h-4 w-14 rounded" /></td>
                    <td className="px-4 py-3"><div className="skeleton h-4 w-6 rounded ml-auto" /></td>
                  </tr>
                ))
              ) : filteredData?.length ? (
                filteredData.map((entry, index) => (
                  <HistoryTableRow
                    key={entry.id}
                    entry={entry}
                    selected={isSelected(entry.id)}
                    index={index}
                    visibleIds={visibleIds}
                    onToggle={onToggleSelection}
                    onPreview={onPreviewPath}
                    onDiff={onDiffPath}
                    onBlacklist={onBlacklistEntry}
                    onRollback={onRollbackEntry}
                    onDecision={onDecisionEntry}
                    isBlacklistPending={addBlacklist.isPending}
                    t={t}
                  />
                ))
              ) : (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-sm" style={{ color: 'var(--text-secondary)' }}>
                    {t('history.no_history')}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {history && history.total_pages > 1 && (
          <div
            className="flex items-center justify-between px-4 py-2.5"
            style={{ borderTop: '1px solid var(--border)' }}
          >
            <span className="text-xs" style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
              {t('page_info', { page: history.page, totalPages: history.total_pages, total: history.total })}
            </span>
            <div className="flex gap-1.5">
              <button
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={page <= 1}
                className="p-1.5 rounded-md transition-all duration-150"
                style={{
                  border: '1px solid var(--border)',
                  backgroundColor: 'var(--bg-primary)',
                  color: 'var(--text-secondary)',
                }}
              >
                <ChevronLeft size={14} />
              </button>
              <button
                onClick={() => setPage((p) => Math.min(history.total_pages, p + 1))}
                disabled={page >= history.total_pages}
                className="p-1.5 rounded-md transition-all duration-150"
                style={{
                  border: '1px solid var(--border)',
                  backgroundColor: 'var(--bg-primary)',
                  color: 'var(--text-secondary)',
                }}
              >
                <ChevronRight size={14} />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Floating BatchActionBar */}
      <BatchActionBar scope={SCOPE} actions={['export']} />

      {/* Decision Log Modal */}
      {decisionEntry && (
        <DecisionLogModal
          mode="history"
          id={decisionEntry.id}
          title={(() => {
            const media = parseMediaTitle(decisionEntry.file_path)
            return `${media.title}${media.episodeCode ? ` · ${media.episodeCode}` : ''}`
          })()}
          onClose={() => setDecisionEntry(null)}
        />
      )}

      {/* Subtitle Editor Modal */}
      {editorFilePath && (
        <SubtitleEditorModal
          filePath={editorFilePath}
          initialMode={editorMode}
          onClose={() => setEditorFilePath(null)}
        />
      )}

      {/* Rollback Confirmation Dialog */}
      {rollbackConfirm && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center"
          style={{ backgroundColor: 'rgba(0,0,0,0.6)' }}
          onClick={(e) => { if (e.target === e.currentTarget) setRollbackConfirm(null) }}
        >
          <div
            className="w-full max-w-sm mx-4 rounded-xl p-5 space-y-4"
            style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2">
                <RotateCcw size={16} style={{ color: 'var(--warning)' }} />
                <h3 className="font-semibold text-sm" style={{ color: 'var(--text-primary)' }}>
                  {t('history.rollback_confirm_title')}
                </h3>
              </div>
              <button
                onClick={() => setRollbackConfirm(null)}
                className="p-1 rounded"
                style={{ color: 'var(--text-muted)' }}
              >
                <X size={14} />
              </button>
            </div>

            <div className="space-y-1.5">
              <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                {t('history.rollback_confirm_text')}
              </div>
              <div
                className="text-xs px-2 py-1.5 rounded font-medium truncate"
                style={{ backgroundColor: 'var(--bg-primary)', color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}
              >
                {(() => {
                  const media = parseMediaTitle(rollbackConfirm.file_path)
                  return `${media.title}${media.episodeCode ? ` · ${media.episodeCode}` : ''}`
                })()}
              </div>
              <div className="text-xs capitalize" style={{ color: 'var(--text-muted)' }}>
                {formatProviderName(rollbackConfirm.provider_name)} · {rollbackConfirm.language} · {rollbackConfirm.format?.toUpperCase()}
              </div>
            </div>

            <div className="flex gap-2 justify-end pt-1">
              <button
                onClick={() => setRollbackConfirm(null)}
                className="px-3 py-1.5 rounded-md text-sm transition-colors"
                style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)', backgroundColor: 'var(--bg-primary)' }}
              >
                {tc('actions.cancel')}
              </button>
              <button
                onClick={handleRollbackConfirm}
                disabled={rollbackPending}
                className="px-3 py-1.5 rounded-md text-sm font-medium transition-colors"
                style={{ backgroundColor: 'var(--warning)', color: 'white', opacity: rollbackPending ? 0.7 : 1 }}
              >
                {t('history.rollback_confirm_action')}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Blacklist Confirmation Dialog */}
      {blacklistConfirm && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center"
          style={{ backgroundColor: 'rgba(0,0,0,0.6)' }}
          onClick={(e) => { if (e.target === e.currentTarget) setBlacklistConfirm(null) }}
        >
          <div
            className="w-full max-w-sm mx-4 rounded-xl p-5 space-y-4"
            style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2">
                <Ban size={16} style={{ color: 'var(--error)' }} />
                <h3 className="font-semibold text-sm" style={{ color: 'var(--text-primary)' }}>
                  {t('history.blacklist_confirm_title')}
                </h3>
              </div>
              <button
                onClick={() => setBlacklistConfirm(null)}
                className="p-1 rounded"
                style={{ color: 'var(--text-muted)' }}
              >
                <X size={14} />
              </button>
            </div>

            <div className="space-y-1.5">
              <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                {t('history.blacklist_confirm_from')}
              </div>
              <div
                className="text-xs px-2 py-1.5 rounded font-medium truncate"
                style={{ backgroundColor: 'var(--bg-primary)', color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}
              >
                {(() => {
                  const media = parseMediaTitle(blacklistConfirm.file_path)
                  return `${media.title}${media.episodeCode ? ` · ${media.episodeCode}` : ''}`
                })()}
              </div>
              <div className="text-xs capitalize" style={{ color: 'var(--text-muted)' }}>
                {blacklistConfirm.provider_name}
              </div>
            </div>

            <label className="flex items-center gap-2 cursor-pointer text-sm select-none" style={{ color: 'var(--text-secondary)' }}>
              <input
                type="checkbox"
                checked={blacklistAlsoDelete}
                onChange={(e) => setBlacklistAlsoDelete(e.target.checked)}
                className="rounded"
              />
              {t('history.blacklist_also_delete')}
            </label>

            <div className="flex gap-2 justify-end pt-1">
              <button
                onClick={() => setBlacklistConfirm(null)}
                className="px-3 py-1.5 rounded-md text-sm transition-colors"
                style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)', backgroundColor: 'var(--bg-primary)' }}
              >
                {tc('actions.cancel')}
              </button>
              <button
                onClick={handleBlacklistConfirm}
                disabled={addBlacklist.isPending}
                className="px-3 py-1.5 rounded-md text-sm font-medium transition-colors"
                style={{ backgroundColor: 'var(--error)', color: 'white', opacity: addBlacklist.isPending ? 0.7 : 1 }}
              >
                {t('history.blacklist_confirm_action')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
