/**
 * MtPendingModal — review surface for pending-original notifications
 * (feature #8b Phase 2, Task 3/4).
 *
 * When a provisional machine-translation's re-seek job runs in
 * `mt_on_original_found="notify"` mode and finds a genuine original, the
 * item is flagged rather than auto-replaced. This modal lists every such
 * item and lets the user approve (install the original, trash the MT) or
 * reject (keep the MT, pin it so it's never re-notified) — one at a time, or
 * approve a selection in the background.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { X, Loader2, Check, CheckCheck, ArrowRight, Languages, FileText } from 'lucide-react'
import {
  useMtPendingItems,
  useApproveMtPending,
  useApproveMtPendingBatch,
  useRejectMtPending,
} from '@/hooks/useApi'
import { toast } from '@/components/shared/Toast'
import { formatRelativeTime } from '@/lib/utils'
import type { MtPendingItem } from '@/api/wanted'

interface MtPendingModalProps {
  open: boolean
  onClose: () => void
}

// A hash-matched subtitle scores this much (providers/base.py): the reference for the quality share.
const PERFECT_SCORE = { episode: 359, movie: 119 } as const
// From this share on series, season and episode match (episodes) — a safe original.
const GOOD_QUALITY_PERCENT = 67

const qualityPercent = (item: MtPendingItem): number | null => {
  const score = item.mt_pending_original.score
  if (typeof score !== 'number') return null
  return Math.min(100, Math.round((score / PERFECT_SCORE[item.item_type === 'movie' ? 'movie' : 'episode']) * 100))
}

const httpStatus = (err: unknown) => (err as { response?: { status?: number } }).response?.status

export function MtPendingModal({ open, onClose }: MtPendingModalProps) {
  const { t } = useTranslation('library')
  const { data, isLoading, isError } = useMtPendingItems()
  const approve = useApproveMtPending()
  const approveBatch = useApproveMtPendingBatch()
  const reject = useRejectMtPending()
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set())

  if (!open) return null

  const items = data?.data ?? []
  const batch = data?.batch
  const batchRunning = batch?.running ?? false
  const busy = approve.isPending || reject.isPending || approveBatch.isPending || batchRunning
  // Only ids still listed count: approved items drop out of the list.
  const selectedIds = items.map((item) => item.id).filter((id) => selected.has(id))
  const allSelected = items.length > 0 && selectedIds.length === items.length
  const goodCount = items.filter((item) => (qualityPercent(item) ?? 0) >= GOOD_QUALITY_PERCENT).length

  const toggle = (itemId: number) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(itemId)) next.delete(itemId)
      else next.add(itemId)
      return next
    })
  }

  const selectGood = () => {
    setSelected(
      new Set(items.filter((item) => (qualityPercent(item) ?? 0) >= GOOD_QUALITY_PERCENT).map((item) => item.id)),
    )
  }

  const toggleAll = () => {
    setSelected(allSelected ? new Set() : new Set(items.map((item) => item.id)))
  }

  const handleApprove = (itemId: number) => {
    approve.mutate(itemId, {
      onSuccess: () => toast(t('mt_pending.approve_success'), 'success'),
      onError: (err: unknown) => {
        // 409: the original could not be installed and the backend put the
        // machine translation back — say so, the generic text implies loss.
        toast(
          t(httpStatus(err) === 409 ? 'mt_pending.approve_not_installed' : 'mt_pending.approve_failed'),
          'error',
        )
      },
    })
  }

  const handleApproveSelected = () => {
    approveBatch.mutate(selectedIds, {
      onSuccess: (result) => {
        toast(t('mt_pending.batch_started', { count: result?.accepted?.length ?? selectedIds.length }), 'success')
        setSelected(new Set())
      },
      onError: (err: unknown) => {
        toast(t(httpStatus(err) === 409 ? 'mt_pending.batch_conflict' : 'mt_pending.batch_failed'), 'error')
      },
    })
  }

  const handleReject = (itemId: number) => {
    reject.mutate(itemId, {
      onSuccess: () => toast(t('mt_pending.reject_success'), 'success'),
      onError: () => toast(t('mt_pending.reject_failed'), 'error'),
    })
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60"
      onClick={(e) => { if (e.target === e.currentTarget) onClose() }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="mt-pending-title"
        className="w-full max-w-4xl max-h-[85vh] rounded-lg flex flex-col bg-surface border border-border"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3 border-b border-border">
          <h2 id="mt-pending-title" className="font-semibold text-sm text-foreground">
            {t('mt_pending.title')}
            {items.length > 0 && (
              <span className="ml-2 text-xs font-normal text-muted tabular-nums">{items.length}</span>
            )}
          </h2>
          <button
            onClick={onClose}
            aria-label={t('mt_pending.close')}
            className="p-1 rounded text-muted hover:text-foreground"
          >
            <X size={16} />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto overflow-x-hidden px-5 py-3 space-y-3">
          <div className="space-y-1 text-sm text-secondary">
            <p className="m-0">{t('mt_pending.description')}</p>
            <ul className="m-0 pl-4 list-disc text-xs text-muted space-y-0.5">
              <li>{t('mt_pending.legend_install')}</li>
              <li>{t('mt_pending.legend_keep')}</li>
            </ul>
          </div>

          {batch && batch.total > 0 && (
            <div
              data-testid="mt-pending-batch-progress"
              className="flex items-center gap-2 rounded-md border border-border px-3 py-2 text-sm text-secondary"
            >
              {batch.running && <Loader2 size={14} className="animate-spin shrink-0" />}
              {t(batch.running ? 'mt_pending.batch_progress' : 'mt_pending.batch_done', {
                done: batch.done,
                total: batch.total,
                installed: batch.installed,
                kept: batch.kept,
                deferred: batch.deferred ?? 0,
              })}
            </div>
          )}

          {isLoading ? (
            <div className="flex items-center gap-2 text-sm py-4 text-secondary">
              <Loader2 size={14} className="animate-spin" />
              {t('mt_pending.loading')}
            </div>
          ) : isError ? (
            <p className="text-sm py-4 text-center text-error">{t('mt_pending.load_failed')}</p>
          ) : items.length === 0 ? (
            <p className="text-sm py-4 text-center text-muted">{t('mt_pending.empty')}</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-3 text-xs text-secondary">
                <label className="flex items-center gap-1.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={toggleAll}
                    disabled={busy}
                    aria-label={t('mt_pending.select_all')}
                    data-testid="mt-pending-select-all"
                  />
                  {t('mt_pending.select_all')}
                </label>
                <button
                  onClick={selectGood}
                  disabled={busy || goodCount === 0}
                  data-testid="mt-pending-select-good"
                  className="px-2 py-0.5 rounded border border-border hover:text-foreground disabled:opacity-50"
                >
                  {t('mt_pending.select_good', { count: goodCount })}
                </button>
              </div>

              <ul className="m-0 p-0 list-none space-y-2" data-testid="mt-pending-list">
                {items.map((item) => {
                  const episode = item.season_episode
                  const label =
                    episode && !item.title.includes(episode) ? `${item.title} — ${episode}` : item.title
                  const original = item.mt_pending_original
                  const quality = qualityPercent(item)
                  const good = (quality ?? 0) >= GOOD_QUALITY_PERCENT
                  return (
                    <li key={item.id} className="rounded-md border border-border p-3 space-y-2">
                      <div className="flex items-start gap-2">
                        <input
                          type="checkbox"
                          checked={selected.has(item.id)}
                          onChange={() => toggle(item.id)}
                          disabled={busy}
                          aria-label={t('mt_pending.select_item', { title: label })}
                          data-testid={`mt-pending-select-${item.id}`}
                          className="mt-1"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="font-medium text-sm text-foreground break-words">{label}</div>
                          <div className="text-[11px] text-muted break-all">{item.file_path}</div>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 pl-6 text-xs">
                        <span className="inline-flex items-center gap-1 rounded bg-page px-2 py-1 text-secondary">
                          <Languages size={12} />
                          {t('mt_pending.now_machine')}
                        </span>
                        <ArrowRight size={12} className="text-muted" aria-hidden />
                        <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1 rounded bg-page px-2 py-1 text-foreground">
                          <FileText size={12} />
                          <span>{t('mt_pending.found_original')}</span>
                          <span className="text-secondary">{original.provider || '—'}</span>
                          {original.format && (
                            <span className="uppercase text-muted">{original.format}</span>
                          )}
                          <span className="text-muted">{t('mt_pending.col_score')}</span>
                          <span className="tabular-nums">{original.score ?? '—'}</span>
                          {quality !== null && (
                            <span
                              data-testid={`mt-pending-quality-${item.id}`}
                              className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${
                                good ? 'bg-success/15 text-success' : 'bg-warning/15 text-warning'
                              }`}
                            >
                              {t(good ? 'mt_pending.quality_good' : 'mt_pending.quality_weak', { percent: quality })}
                            </span>
                          )}
                        </span>
                        {original.found_at && (
                          <span className="text-muted">{formatRelativeTime(original.found_at)}</span>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center justify-end gap-2 pl-6">
                        <button
                          onClick={() => handleReject(item.id)}
                          disabled={busy}
                          title={t('mt_pending.reject_hint')}
                          data-testid={`mt-pending-reject-${item.id}`}
                          className="px-2.5 py-1 rounded text-xs font-medium border border-border text-secondary hover:text-foreground disabled:opacity-50"
                        >
                          {t('mt_pending.reject')}
                        </button>
                        <button
                          onClick={() => handleApprove(item.id)}
                          disabled={busy}
                          title={t('mt_pending.approve_hint')}
                          data-testid={`mt-pending-approve-${item.id}`}
                          className="flex items-center gap-1 px-2.5 py-1 rounded text-xs font-medium text-white bg-success hover:opacity-90 disabled:opacity-50"
                        >
                          <Check size={12} />
                          {t('mt_pending.approve')}
                        </button>
                      </div>
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </div>

        {/* Footer — bulk approval */}
        {items.length > 0 && (
          <div className="flex items-center justify-between gap-3 px-5 py-3 border-t border-border">
            <span data-testid="mt-pending-selected-count" className="text-sm text-secondary">
              {t('mt_pending.selected_count', { count: selectedIds.length })}
            </span>
            <button
              onClick={handleApproveSelected}
              disabled={busy || selectedIds.length === 0}
              data-testid="mt-pending-approve-selected"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded text-sm font-medium text-white bg-success hover:opacity-90 disabled:opacity-50"
            >
              <CheckCheck size={14} />
              {t('mt_pending.approve_selected')}
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
