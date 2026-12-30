/**
 * InteractiveSearchModal — arr-style manual subtitle search modal.
 *
 * Shows all provider results for a wanted item or episode. Users can filter
 * by language, format, and provider, then download any result with or without
 * translation via a per-row popover.
 */

import { useState, useEffect, useRef, useCallback } from 'react'
import { createPortal } from 'react-dom'
import { useQueryClient } from '@tanstack/react-query'
import { X, Loader2, Search, Download, RefreshCw, AlertCircle, ChevronsRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  useSearchInteractive,
  useSearchInteractiveEpisode,
  useDownloadSpecific,
  useDownloadSpecificEpisode,
} from '@/hooks/useApi'
import { toast } from '@/components/shared/Toast'
import { ScoreBreakdown } from '@/components/shared/ScoreBreakdown'
import { ResultFlagBadges } from '@/components/shared/SubtitleBadges'
import type { InteractiveSearchResult } from '@/api/client'

interface InteractiveSearchModalProps {
  open: boolean
  itemTitle: string
  itemId?: number
  episodeId?: number
  /** Standalone episodes only: the video path the backend resolves the
   *  episode by when it has no wanted item yet (#226). */
  episodeFilePath?: string
  /** The Sonarr instance the episode belongs to (ids repeat across instances, #69). */
  instance?: string | null
  onClose: () => void
  onDownloaded: () => void
}

interface PopoverState {
  rowKey: string
  top: number
  left: number
  result: InteractiveSearchResult
}

export function InteractiveSearchModal({
  open,
  itemTitle,
  itemId,
  episodeId,
  episodeFilePath,
  instance,
  onClose,
  onDownloaded,
}: InteractiveSearchModalProps) {
  const { t } = useTranslation('library')
  const [langFilter, setLangFilter] = useState('')
  const [formatFilter, setFormatFilter] = useState('')
  const [providerFilter, setProviderFilter] = useState('')
  const [popover, setPopover] = useState<PopoverState | null>(null)

  const downloadingRef = useRef<string | null>(null)
  const queryClient = useQueryClient()

  // The profile's provider list applies by default; this widens past it.
  // Until 1.14.1 the manual search always ignored the list, silently — a
  // profile limited to one provider still queried two dozen and could write a
  // result from a provider it excluded (forgejo #18).
  const [allProviders, setAllProviders] = useState(false)

  // Only one of itemId/episodeId is used — choose the right query hook
  const wantedQuery = useSearchInteractive(itemId ?? null, open && !!itemId, allProviders)
  const episodeQuery = useSearchInteractiveEpisode(
    episodeId ?? null,
    open && !!episodeId,
    allProviders,
    episodeFilePath,
    instance,
  )

  const query = itemId ? wantedQuery : episodeQuery
  const downloadWanted = useDownloadSpecific()
  const downloadEpisode = useDownloadSpecificEpisode()

  // Close popover on Escape, close modal on Escape if no popover
  useEffect(() => {
    if (!open) return
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (popover) setPopover(null)
        else onClose()
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [open, popover, onClose])

  // Dismiss popover on outside click
  useEffect(() => {
    if (!popover) return
    const handler = (e: MouseEvent) => {
      const target = e.target as Element
      if (!target.closest('[data-popover]') && !target.closest('[data-download-btn]')) {
        setPopover(null)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [popover])

  // Reset filters when modal opens with a new item
  useEffect(() => {
    if (open) {
      setLangFilter('')
      setFormatFilter('')
      setProviderFilter('')
      setPopover(null)
    }
  }, [open, itemId, episodeId])

  const handleDownloadBtn = useCallback((e: React.MouseEvent<HTMLButtonElement>, result: InteractiveSearchResult) => {
    const rowKey = `${result.provider_name}:${result.subtitle_id}`
    if (popover?.rowKey === rowKey) {
      setPopover(null)
      return
    }
    const rect = e.currentTarget.getBoundingClientRect()
    setPopover({
      rowKey,
      top: rect.bottom + 4,
      left: rect.left,
      result,
    })
  }, [popover])

  const handleDownload = useCallback(async (translate: boolean) => {
    if (!popover) return
    const { result } = popover
    const rowKey = `${result.provider_name}:${result.subtitle_id}`
    if (downloadingRef.current === rowKey) return
    downloadingRef.current = rowKey
    setPopover(null)

    try {
      const payload = {
        provider_name: result.provider_name,
        subtitle_id: result.subtitle_id,
        language: result.language,
        translate,
      }

      let res
      if (itemId) {
        res = await downloadWanted.mutateAsync({ itemId, payload })
      } else if (episodeId) {
        res = await downloadEpisode.mutateAsync({ episodeId, payload, filePath: episodeFilePath, instance })
      }

      if (res?.success) {
        toast(translate ? t('interactive_search.downloaded_translated') : t('interactive_search.downloaded_success'), 'success')
        queryClient.invalidateQueries({ queryKey: ['jobs'] })
        queryClient.invalidateQueries({ queryKey: ['history'] })
        queryClient.invalidateQueries({ queryKey: ['wanted'] })
        queryClient.invalidateQueries({ queryKey: ['series-subtitles'] })
        onDownloaded()
      } else {
        toast(res?.error ?? t('interactive_search.download_failed'), 'error')
      }
    } catch {
      toast(t('interactive_search.download_failed'), 'error')
    } finally {
      downloadingRef.current = null
    }
  }, [popover, itemId, episodeId, episodeFilePath, instance, downloadWanted, downloadEpisode, onDownloaded, queryClient])

  if (!open) return null

  const results: InteractiveSearchResult[] = query.data?.results ?? []
  const isLoading = query.isLoading || query.isFetching

  // Derive unique filter options from results
  const languages = [...new Set(results.map(r => r.language).filter(Boolean))].sort()
  const formats = [...new Set(results.map(r => r.format).filter(Boolean))].sort()
  const providers = [...new Set(results.map(r => r.provider_name).filter(Boolean))].sort()

  const filtered = results.filter(r =>
    (!langFilter || r.language === langFilter) &&
    (!formatFilter || r.format === formatFilter) &&
    (!providerFilter || r.provider_name === providerFilter)
  )

  const isDownloading = downloadWanted.isPending || downloadEpisode.isPending

  return createPortal(
    <>
      {/* Backdrop */}
      <div
        className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm"
        onClick={() => { setPopover(null); onClose() }}
      />

      {/* Modal */}
      <div
        className="fixed inset-0 z-50 flex items-center justify-center p-4 pointer-events-none"
        aria-label={`${t('interactive_search.title')} · ${itemTitle}`}
        aria-modal="true"
        role="dialog"
      >
        <div
          className="pointer-events-auto w-full max-w-4xl rounded-lg shadow-2xl flex flex-col max-h-[85vh] overflow-hidden"
          style={{ backgroundColor: 'var(--bg-elevated)', border: '1px solid var(--border)' }}
          onClick={e => e.stopPropagation()}
        >
          {/* Header */}
          <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--border)]">
            <div className="flex items-center gap-3 min-w-0">
              <Search className="w-5 h-5 text-teal-400 shrink-0" />
              <div className="min-w-0">
                <p className="text-xs uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>{t('interactive_search.title')}</p>
                <h2 className="text-sm font-semibold truncate" style={{ color: 'var(--text-primary)' }}>{itemTitle}</h2>
              </div>
            </div>
            <div className="flex items-center gap-2 ml-3">
              {!isLoading && (
                <button
                  onClick={() => query.refetch()}
                  className="p-1.5 text-slate-400 hover:text-white hover:bg-white/10 rounded-lg transition-colors"
                  title={t('interactive_search.retry')}
                >
                  <RefreshCw className="w-4 h-4" />
                </button>
              )}
              <button
                aria-label={t('interactive_search.close')}
                onClick={onClose}
                className="p-1.5 text-slate-400 hover:text-white hover:bg-white/10 rounded-lg transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Filter bar */}
          <div className="px-5 py-3 border-b border-[var(--border)] flex flex-wrap gap-2 items-center">
            <FilterSelect
              label={t('interactive_search.filter_lang')}
              value={langFilter}
              onChange={setLangFilter}
              options={languages}
              allLabel={t('interactive_search.filter_all')}
            />
            <FilterSelect
              label={t('interactive_search.filter_format')}
              value={formatFilter}
              onChange={setFormatFilter}
              options={formats}
              allLabel={t('interactive_search.filter_all')}
            />
            <FilterSelect
              label={t('interactive_search.filter_provider')}
              value={providerFilter}
              onChange={setProviderFilter}
              options={providers}
              allLabel={t('interactive_search.filter_all')}
            />
            {(langFilter || formatFilter || providerFilter) && (
              <button
                onClick={() => { setLangFilter(''); setFormatFilter(''); setProviderFilter('') }}
                className="text-xs text-slate-400 hover:text-white px-2 py-1 rounded transition-colors"
              >
                {t('interactive_search.filter_reset')}
              </button>
            )}
            <label
              className="ml-auto flex items-center gap-1.5 text-xs text-slate-400 cursor-pointer"
              title={t('interactive_search.all_providers_hint')}
            >
              <input
                type="checkbox"
                checked={allProviders}
                onChange={(e) => setAllProviders(e.target.checked)}
                data-testid="interactive-search-all-providers"
              />
              {t('interactive_search.all_providers')}
            </label>
            <span className="text-xs text-slate-500">
              {isLoading ? t('interactive_search.loading') : t('interactive_search.results_count_other', { count: filtered.length })}
            </span>
          </div>

          {/* Results */}
          <div className="flex-1 overflow-auto min-h-0">
            {isLoading && (
              <div className="flex flex-col items-center justify-center py-16 gap-3 text-slate-400">
                <Loader2 className="w-8 h-8 animate-spin text-teal-400" />
                <p className="text-sm">{t('interactive_search.searching_providers')}</p>
              </div>
            )}

            {!isLoading && query.isError && (
              <div className="flex flex-col items-center justify-center py-16 gap-3 text-red-400">
                <AlertCircle className="w-8 h-8" />
                <p className="text-sm">{t('interactive_search.search_failed')}</p>
              </div>
            )}

            {!isLoading && !query.isError && filtered.length === 0 && (
              <div className="flex flex-col items-center justify-center py-16 gap-3 text-slate-500">
                <Search className="w-8 h-8" />
                <p className="text-sm">{results.length === 0 ? t('interactive_search.no_results') : t('interactive_search.no_results_filter')}</p>
                {results.length === 0 && !allProviders && (
                  <button
                    type="button"
                    onClick={() => setAllProviders(true)}
                    className="text-xs underline"
                    data-testid="interactive-search-widen"
                  >
                    {t('interactive_search.no_results_try_all')}
                  </button>
                )}
              </div>
            )}

            {!isLoading && filtered.length > 0 && (
              <table className="w-full text-sm">
                <thead className="sticky top-0 border-b border-[var(--border)]" style={{ backgroundColor: 'var(--bg-elevated)' }}>
                  <tr className="text-left text-xs uppercase tracking-wider" style={{ color: 'var(--text-secondary)' }}>
                    <th className="px-4 py-2.5 font-medium">{t('interactive_search.col_provider')}</th>
                    <th className="px-4 py-2.5 font-medium">{t('interactive_search.col_filename')}</th>
                    <th className="px-4 py-2.5 font-medium w-12">{t('interactive_search.col_lang')}</th>
                    <th className="px-4 py-2.5 font-medium w-12">{t('interactive_search.col_format')}</th>
                    <th className="px-4 py-2.5 font-medium w-16 text-right">{t('interactive_search.col_score')}</th>
                    <th className="px-4 py-2.5 font-medium w-12 text-right">{t('interactive_search.col_flags')}</th>
                    <th className="px-4 py-2.5 font-medium w-12"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)]">
                  {filtered.map((result) => {
                    const key = `${result.provider_name}:${result.subtitle_id}`
                    const isPopoverOpen = popover?.rowKey === key
                    const isAss = result.format === 'ass'
                    return (
                      <tr
                        key={key}
                        className="hover:bg-white/[0.02] transition-colors"
                      >
                        <td className="px-4 py-2.5">
                          <span className="text-teal-400 font-medium capitalize text-xs">
                            {result.provider_name}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 max-w-xs">
                          <div className="text-slate-200 truncate text-xs" title={result.filename}>
                            {result.filename || <span className="text-slate-500 italic">—</span>}
                          </div>
                          {result.release_info && (
                            <div className="text-slate-500 text-xs truncate mt-0.5" title={result.release_info}>
                              {result.release_info}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-2.5">
                          <span className="text-slate-300 text-xs uppercase">{result.language}</span>
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={`text-xs font-mono px-1.5 py-0.5 rounded ${
                              isAss
                                ? 'bg-teal-500/20 text-teal-300'
                                : 'bg-slate-700/60 text-slate-400'
                            }`}
                          >
                            {result.format?.toUpperCase()}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <ScoreBreakdown score={result.score} breakdown={result.score_breakdown ?? {}} />
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <div className="flex items-center justify-end gap-1">
                            <ResultFlagBadges flags={result} />
                          </div>
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <button
                            aria-label={`${t('interactive_search.download')} · ${result.filename}`}
                            data-download-btn
                            onClick={(e) => handleDownloadBtn(e, result)}
                            disabled={isDownloading}
                            className={`p-1.5 rounded-lg transition-colors ${
                              isPopoverOpen
                                ? 'bg-teal-500/20 text-teal-300'
                                : 'text-slate-400 hover:text-white hover:bg-white/10'
                            }`}
                            title={t('interactive_search.download')}
                          >
                            <Download className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            )}
          </div>

          {/* Footer */}
          <div className="px-5 py-3 border-t border-[var(--border)] flex items-center justify-end">
            <button
              onClick={onClose}
              className="px-4 py-2 text-sm text-slate-300 hover:text-white bg-white/5 hover:bg-white/10 rounded-lg transition-colors"
            >
              {t('interactive_search.close')}
            </button>
          </div>
        </div>
      </div>

      {/* Download popover (position:fixed to escape overflow:auto table) */}
      {popover && (
        <div
          data-popover
          className="fixed z-[60] rounded-lg shadow-xl py-1 min-w-[220px]"
          style={{ top: popover.top, left: popover.left, backgroundColor: 'var(--bg-elevated)', border: '1px solid var(--border-hover)' }}
        >
          <button
            onClick={() => handleDownload(false)}
            disabled={isDownloading}
            className="w-full flex items-center gap-2.5 px-4 py-2.5 text-sm transition-colors disabled:opacity-50"
            style={{ color: 'var(--text-primary)' }}
            onMouseEnter={(e) => { e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)' }}
            onMouseLeave={(e) => { e.currentTarget.style.backgroundColor = '' }}
          >
            <Download className="w-4 h-4" style={{ color: 'var(--text-muted)' }} />
            {t('interactive_search.download_only')}
          </button>
          <button
            onClick={() => handleDownload(true)}
            disabled={isDownloading}
            className="w-full flex items-center gap-2.5 px-4 py-2.5 text-sm transition-colors disabled:opacity-50"
            style={{ color: 'var(--text-primary)' }}
            onMouseEnter={(e) => { e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)' }}
            onMouseLeave={(e) => { e.currentTarget.style.backgroundColor = '' }}
          >
            <ChevronsRight className="w-4 h-4" style={{ color: 'var(--accent)' }} />
            {t('interactive_search.download_translate')}
          </button>
        </div>
      )}
    </>,
    document.body
  )
}

// ─── FilterSelect ─────────────────────────────────────────────────────────────

interface FilterSelectProps {
  label: string
  value: string
  onChange: (v: string) => void
  options: string[]
}

function FilterSelect({ label, value, onChange, options, allLabel }: FilterSelectProps & { allLabel: string }) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={e => onChange(e.target.value)}
      className="text-xs rounded px-2.5 py-1.5 focus:outline-none transition-colors"
      style={{ backgroundColor: 'var(--bg-primary)', border: '1px solid var(--border)', color: 'var(--text-secondary)' }}
    >
      <option value="">{label}: {allLabel}</option>
      {options.map(opt => (
        <option key={opt} value={opt}>{opt.toUpperCase()}</option>
      ))}
    </select>
  )
}
