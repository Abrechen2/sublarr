import { Fragment } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Search, RefreshCw, Eye, EyeOff, Play, Loader2,
  CheckSquare, Square, Download, ScanSearch, FlaskConical, ListTree,
} from 'lucide-react'
import { StatusBadge, SubtitleTypeBadge } from '@/components/shared/StatusBadge'
import { ScoreBreakdown } from '@/components/shared/ScoreBreakdown'
import { ResultFlagBadges } from '@/components/shared/SubtitleBadges'
import { formatRelativeTime, truncatePath } from '@/lib/utils'
import type { WantedSearchResponse } from '@/lib/types'
import type { WantedItem } from '@/types/wanted'
import { ProbeStateChip } from './ProbeStateChip'
import { SubtitlePresencePills } from '@/pages/wanted/SubtitlePresencePills'

export function formatRetryCountdown(retryAfter: string | null): string | null {
  if (!retryAfter) return null
  const diff = new Date(retryAfter).getTime() - Date.now()
  if (diff <= 0) return null
  const totalMinutes = Math.floor(diff / 60_000)
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  return hours > 0 ? `${hours}h ${minutes}m` : `${minutes}m`
}

/**
 * How long an item is parked, in a unit a human reads at a glance.
 *
 * `formatRetryCountdown` speaks hours and minutes, which is right for the
 * short adaptive backoff and useless for slow mode: a 30-day window renders as
 * "720h 0m". Days below a day would be equally wrong, so each range keeps its
 * own unit.
 */
export function formatParkedFor(retryAfter: string | null): string | null {
  if (!retryAfter) return null
  const diff = new Date(retryAfter).getTime() - Date.now()
  if (diff <= 0) return null
  if (diff < 86_400_000) return formatRetryCountdown(retryAfter)
  return `${String(Math.round(diff / 86_400_000))}d`
}

/**
 * Marks an item the scheduler will not touch yet.
 *
 * Without this the parked portion of a queue was invisible on the list — the
 * state lived only inside the dry-run modal, one item at a time — so a queue
 * idling after an outage looked exactly like a queue that was still broken.
 */
export function ParkedBadge({ retryAfter }: { retryAfter: string | null }) {
  const { t } = useTranslation('library')
  const when = formatParkedFor(retryAfter)
  if (!when) return null
  return (
    <span
      className="inline-flex items-center rounded-full bg-elevated px-1.5 py-0.5 text-[10px] font-medium text-muted"
      title={t('wanted_row.parked_title')}
    >
      {t('wanted_row.parked', { when })}
    </span>
  )
}

interface FailureReasonRowProps {
  error: string
  retryAfter: string | null
  searchCount: number
}

export function FailureReasonRow({ error, retryAfter, searchCount }: FailureReasonRowProps) {
  const { t } = useTranslation('library')
  if (!error) return null
  const countdown = formatRetryCountdown(retryAfter)
  return (
    <div style={{
      display: 'flex', alignItems: 'flex-start', gap: '8px',
      padding: '5px 10px', marginTop: '4px',
      background: 'color-mix(in srgb, var(--error) 8%, transparent)',
      borderLeft: '3px solid var(--error)',
      borderRadius: '0 4px 4px 0', fontSize: '12px',
      color: 'var(--text-secondary)',
    }}>
      <span style={{ color: 'var(--error)', flexShrink: 0 }}>✗</span>
      <div>
        {error}
        <span style={{ marginLeft: '6px', color: 'var(--text-muted)' }}>
          ({t('wanted_row.attempts', { count: searchCount })})
        </span>
        {countdown && (
          <span style={{ marginLeft: '6px', color: 'var(--text-muted)' }}>
            · {t('wanted_row.next_retry', { countdown })}
          </span>
        )}
      </div>
    </div>
  )
}

interface SearchResultsRowProps {
  results: WantedSearchResponse | null
  isLoading: boolean
  onBlacklist: (providerName: string, subtitleId: string, language: string) => void
  t: (key: string, opts?: Record<string, unknown>) => string
}

export function SearchResultsRow({ results, isLoading, onBlacklist, t }: SearchResultsRowProps) {
  if (isLoading) {
    return (
      <tr style={{ backgroundColor: 'var(--bg-primary)' }}>
        <td colSpan={9} className="px-6 py-4">
          <div className="flex items-center gap-2 text-sm" style={{ color: 'var(--text-secondary)' }}>
            <Loader2 size={14} className="animate-spin" />
            {t('wanted.searching_providers')}
          </div>
        </td>
      </tr>
    )
  }

  if (!results) return null

  const allResults = [
    ...(results.target_results ?? []).map((r) => ({ ...r, _type: 'target' as const })),
    ...(results.source_results ?? []).map((r) => ({ ...r, _type: 'source' as const })),
  ]

  if (allResults.length === 0) {
    return (
      <tr style={{ backgroundColor: 'var(--bg-primary)' }}>
        <td colSpan={9} className="px-6 py-4 text-sm" style={{ color: 'var(--text-muted)' }}>
          {t('wanted.no_results_found')}
        </td>
      </tr>
    )
  }

  return (
    <tr style={{ backgroundColor: 'var(--bg-primary)' }}>
      <td colSpan={9} className="px-4 py-2">
        <div className="rounded-md overflow-hidden" style={{ border: '1px solid var(--border)' }}>
          <table className="w-full">
            <thead>
              <tr style={{ backgroundColor: 'var(--bg-surface)', borderBottom: '1px solid var(--border)' }}>
                <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-3 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('wanted_row.col_provider')}</th>
                <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-3 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('wanted_row.col_type')}</th>
                <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-3 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('wanted_row.col_format')}</th>
                <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-3 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('wanted_row.col_score')}</th>
                <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-3 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('wanted_row.col_release')}</th>
                <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-3 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('wanted_row.col_lang')}</th>
                <th className="text-right text-[10px] font-semibold uppercase tracking-wider px-3 py-1.5" style={{ color: 'var(--text-muted)' }}></th>
              </tr>
            </thead>
            <tbody>
              {allResults.map((r, i) => (
                <tr
                  key={`${r.provider}-${r.subtitle_id}-${i}`}
                  style={{ borderBottom: i < allResults.length - 1 ? '1px solid var(--border)' : undefined }}
                >
                  <td className="px-3 py-1.5 text-xs" style={{ fontFamily: 'var(--font-mono)' }}>
                    {r.provider}
                  </td>
                  <td className="px-3 py-1.5">
                    <span
                      className="text-[10px] px-1.5 py-0.5 rounded uppercase font-medium"
                      style={{
                        backgroundColor: r._type === 'target' ? 'rgba(16,185,129,0.1)' : 'rgba(29,184,212,0.1)',
                        color: r._type === 'target' ? 'var(--success)' : 'var(--accent)',
                      }}
                    >
                      {r._type === 'target' ? t('wanted_row.target') : t('wanted_row.source')}
                    </span>
                  </td>
                  <td className="px-3 py-1.5">
                    <span
                      className="text-[10px] px-1.5 py-0.5 rounded uppercase font-bold"
                      style={{
                        backgroundColor: r.format === 'ass' ? 'rgba(16,185,129,0.1)' : 'var(--bg-surface)',
                        color: r.format === 'ass' ? 'var(--success)' : 'var(--text-secondary)',
                        fontFamily: 'var(--font-mono)',
                      }}
                    >
                      {r.format}
                    </span>
                  </td>
                  <td className="px-3 py-1.5">
                    <span className="inline-flex items-center gap-1.5">
                      <ScoreBreakdown score={r.score} breakdown={r.score_breakdown ?? {}} />
                      <ResultFlagBadges flags={r} />
                    </span>
                  </td>
                  <td className="px-3 py-1.5 text-xs truncate max-w-[200px]" title={r.release_info || r.filename} style={{ color: 'var(--text-secondary)' }}>
                    {r.release_info || r.filename || '-'}
                  </td>
                  <td className="px-3 py-1.5 text-xs uppercase" style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
                    {r.language}
                  </td>
                  <td className="px-3 py-1.5 text-right">
                    <button
                      onClick={() => onBlacklist(r.provider, r.subtitle_id, r.language)}
                      className="p-0.5 rounded transition-colors duration-150"
                      title={t('wanted.blacklist_subtitle')}
                      style={{ color: 'var(--text-muted)' }}
                      onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--error)')}
                      onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
                    >
                      <Search size={12} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </td>
    </tr>
  )
}


export interface WantedTableRowProps {
  item: WantedItem
  itemIndex: number
  isSelected: boolean
  expandedItem: number | null
  sourceLanguage: string
  searchingItems: Set<number>
  searchResults: Record<number, WantedSearchResponse>
  extractingItemId: number | null
  searchPending: boolean
  processPending: boolean
  retranslatePending: boolean
  translationEnabled: boolean
  visibleIds: number[]
  scope: 'wanted'
  onToggleItem: (scope: 'wanted', id: number, idx: number, shift: boolean, ids: number[]) => void
  onSearch: (itemId: number) => void
  onProcess: (itemId: number) => void
  processingItemId: number | null
  onExtract: (itemId: number, targetLanguage?: string) => void
  onRetranslate: (itemId: number) => void
  onUpdateStatus: (itemId: number, status: string) => void
  onPreview: (filePath: string) => void
  onInteractiveSearch: (item: { id: number; title: string }) => void
  onDryRun: (item: { id: number; title: string }) => void
  onBlacklist: (itemId: number, providerName: string, subtitleId: string, language: string) => void
}

function deriveSubtitlePath(mediaPath: string, lang: string, format: string): string {
  const lastDot = mediaPath.lastIndexOf('.')
  const base = lastDot > 0 ? mediaPath.substring(0, lastDot) : mediaPath
  return `${base}.${lang}.${format}`
}

interface WantedRowActionsProps {
  item: WantedItem
  processingItemId: number | null
  extractingItemId: number | null
  processPending: boolean
  retranslatePending: boolean
  translationEnabled: boolean
  onProcess: (itemId: number) => void
  onExtract: (itemId: number, targetLanguage?: string) => void
  onRetranslate: (itemId: number) => void
  onUpdateStatus: (itemId: number, status: string) => void
  onPreview: (filePath: string) => void
  onInteractiveSearch: (item: { id: number; title: string }) => void
  onDryRun: (item: { id: number; title: string }) => void
  onDecisionLog?: (item: { id: number; title: string }) => void
}

export function WantedRowActions({
  item,
  processingItemId,
  extractingItemId,
  processPending,
  retranslatePending,
  translationEnabled,
  onProcess,
  onExtract,
  onRetranslate,
  onUpdateStatus,
  onPreview,
  onInteractiveSearch,
  onDryRun,
  onDecisionLog,
}: WantedRowActionsProps) {
  const { t } = useTranslation('library')
  return (
    <div className="flex items-center justify-end gap-1">
      {onDecisionLog && item.has_decision_log && (
        <button
          onClick={() => onDecisionLog({ id: item.id, title: item.title })}
          className="p-1 rounded transition-colors duration-150"
          title={t('wanted_row.decision_log')}
          style={{ color: 'var(--text-muted)' }}
          onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
          onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
        >
          <ListTree size={14} />
        </button>
      )}
      {(item.existing_sub === 'ass' || item.existing_sub === 'srt') && item.file_path && item.target_language && (
        <button
          onClick={() => onPreview(deriveSubtitlePath(item.file_path, item.target_language, item.existing_sub))}
          className="p-1 rounded transition-colors duration-150"
          title={t('wanted_row.preview_subtitle')}
          style={{ color: 'var(--text-muted)' }}
          onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
          onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
        >
          <Eye size={14} />
        </button>
      )}
      <button
        data-testid="wanted-search-btn"
        onClick={() => onProcess(item.id)}
        disabled={processingItemId === item.id}
        className="p-1 rounded transition-colors duration-150"
        title={t('wanted.search_providers')}
        style={{ color: 'var(--text-muted)' }}
        onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
        onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
      >
        {processingItemId === item.id
          ? <Loader2 size={14} className="animate-spin" />
          : <Search size={14} />}
      </button>
      {(item.existing_sub === 'embedded_ass' || item.existing_sub === 'embedded_srt') && (
        <button
          onClick={() => onExtract(item.id, item.target_language)}
          disabled={extractingItemId === item.id}
          className="p-1 rounded transition-colors duration-150"
          title={t('wanted.extract_embedded')}
          style={{ color: 'var(--text-muted)' }}
          onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
          onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
        >
          {extractingItemId === item.id ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
        </button>
      )}
      <button
        onClick={() => onInteractiveSearch({ id: item.id, title: item.title })}
        className="p-1 rounded transition-colors duration-150"
        title={t('wanted_row.interactive_search')}
        style={{ color: 'var(--text-muted)' }}
        onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
        onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
      >
        <ScanSearch size={14} />
      </button>
      <button
        data-testid="wanted-dry-run-btn"
        onClick={() => onDryRun({ id: item.id, title: item.title })}
        className="p-1 rounded transition-colors duration-150"
        title={t('wanted_row.dry_run')}
        style={{ color: 'var(--text-muted)' }}
        onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
        onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
      >
        <FlaskConical size={14} />
      </button>
      <button
        data-testid="wanted-process-btn"
        onClick={() => onProcess(item.id)}
        disabled={processPending || item.status === 'searching'}
        className="p-1 rounded transition-colors duration-150"
        title={t('wanted.download_translate')}
        style={{ color: 'var(--text-muted)' }}
        onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--success)')}
        onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
      >
        <Play size={14} />
      </button>
      {translationEnabled && (
        <button
          onClick={() => onRetranslate(item.id)}
          disabled={retranslatePending}
          className="p-1 rounded transition-colors duration-150"
          title={t('wanted.re_translate')}
          style={{ color: 'var(--text-muted)' }}
          onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--warning)')}
          onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
        >
          <RefreshCw size={14} />
        </button>
      )}
      <button
        onClick={() => onUpdateStatus(item.id, item.status === 'ignored' ? 'wanted' : 'ignored')}
        className="p-1 rounded transition-colors duration-150"
        title={item.status === 'ignored' ? t('wanted.un_ignore_action') : t('wanted.ignore_action')}
        style={{ color: 'var(--text-muted)' }}
        onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--accent)')}
        onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--text-muted)')}
      >
        {item.status === 'ignored' ? <Eye size={14} /> : <EyeOff size={14} />}
      </button>
    </div>
  )
}

export function WantedTableRow({
  item,
  itemIndex,
  isSelected,
  expandedItem,
  sourceLanguage,
  searchingItems,
  searchResults,
  extractingItemId,
  searchPending: _searchPending,
  processPending,
  retranslatePending,
  translationEnabled,
  visibleIds,
  scope,
  onToggleItem,
  onSearch: _onSearch,
  onProcess,
  processingItemId,
  onExtract,
  onRetranslate,
  onUpdateStatus,
  onPreview,
  onInteractiveSearch,
  onDryRun,
  onBlacklist,
}: WantedTableRowProps) {
  const { t } = useTranslation('library')

  return (
    <Fragment key={item.id}>
      <tr
        data-testid="wanted-item"
        className="transition-colors duration-100"
        style={{ borderBottom: '1px solid var(--border)', animationDelay: `${Math.min(itemIndex * 30, 300)}ms` }}
        onMouseEnter={(e) => (e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)')}
        onMouseLeave={(e) => (e.currentTarget.style.backgroundColor = 'transparent')}
      >
        <td className="px-3 py-2.5 w-8">
          <button
            onClick={(e) => {
              const idx = visibleIds.indexOf(item.id)
              onToggleItem(scope, item.id, idx, e.shiftKey, visibleIds)
            }}
            aria-label={t('common:studio.pickOne', { name: item.title || item.file_path })} aria-pressed={isSelected} className="p-0.5"
            style={{ color: 'var(--text-muted)' }}
          >
            {isSelected ? (
              <CheckSquare size={14} style={{ color: 'var(--accent)' }} />
            ) : (
              <Square size={14} />
            )}
          </button>
        </td>
        <td className="px-3 py-2.5" title={item.file_path}>
          <div className="flex items-center gap-1.5">
            <span
              className="truncate max-w-xs text-sm"
              style={{ fontFamily: 'var(--font-mono)', fontSize: '12px' }}
            >
              {item.title || truncatePath(item.file_path)}
            </span>
            {item.target_language && (
              <span
                className="shrink-0 px-1.5 py-0.5 rounded text-[10px] font-bold uppercase"
                style={{
                  backgroundColor: 'var(--accent-bg)',
                  color: 'var(--accent)',
                  fontFamily: 'var(--font-mono)',
                }}
              >
                {item.target_language}
              </span>
            )}
            {item.instance_name && (
              <span
                className="shrink-0 px-1.5 py-0.5 rounded text-[10px] font-medium"
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  color: 'var(--text-secondary)',
                  border: '1px solid var(--border)',
                }}
              >
                {item.instance_name}
              </span>
            )}
          </div>
        </td>
        <td className="px-3 py-2.5">
          <span className="text-xs" style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
            {item.season_episode || (item.item_type === 'movie' ? t('wanted.movie') : '\u2014')}
          </span>
        </td>
        <td className="px-3 py-2.5">
          <div className="flex flex-col gap-0.5">
            <div className="flex items-center gap-1.5">
              <StatusBadge status={item.status} />
              <SubtitleTypeBadge subtitleType={item.subtitle_type} />
              {item.status !== 'found' && <ParkedBadge retryAfter={item.retry_after} />}
              <ProbeStateChip state={item.probe_state} reason={item.probe_reason} />
            </div>
            {item.status === 'failed' && (
              <FailureReasonRow
                error={item.error}
                retryAfter={item.retry_after}
                searchCount={item.search_count}
              />
            )}
          </div>
        </td>
        <td className="px-3 py-2.5 hidden sm:table-cell">
          <SubtitlePresencePills
            existingSub={item.existing_sub}
            targetLanguage={item.target_language}
            sourceLanguage={sourceLanguage}
            embeddedLanguages={item.embedded_languages ?? []}
            upgradeCandidate={item.upgrade_candidate === 1}
          />
        </td>
        <td
          className="px-3 py-2.5 text-xs tabular-nums hidden md:table-cell"
          style={{ color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}
        >
          {item.search_count}
        </td>
        <td
          className="px-3 py-2.5 text-xs tabular-nums hidden lg:table-cell"
          style={{ color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}
        >
          {item.last_search_at ? formatRelativeTime(item.last_search_at) : t('wanted.never')}
        </td>
        <td
          className="px-3 py-2.5 text-xs tabular-nums hidden lg:table-cell"
          style={{ color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}
        >
          {item.added_at ? formatRelativeTime(item.added_at) : ''}
        </td>
        <td className="px-4 py-2.5 text-right" style={{ position: 'sticky', right: 0, backgroundColor: 'var(--bg-elevated)' }}>
          <WantedRowActions
            item={item}
            processingItemId={processingItemId}
            extractingItemId={extractingItemId}
            processPending={processPending}
            retranslatePending={retranslatePending}
            translationEnabled={translationEnabled}
            onProcess={onProcess}
            onExtract={onExtract}
            onRetranslate={onRetranslate}
            onUpdateStatus={onUpdateStatus}
            onPreview={onPreview}
            onInteractiveSearch={onInteractiveSearch}
            onDryRun={onDryRun}
          />
        </td>
      </tr>
      {/* Expandable search results */}
      {expandedItem === item.id && (
        <SearchResultsRow
          results={searchResults[item.id] ?? null}
          isLoading={searchingItems.has(item.id)}
          t={t}
          onBlacklist={(providerName, subtitleId, language) =>
            onBlacklist(item.id, providerName, subtitleId, language)
          }
        />
      )}
    </Fragment>
  )
}
