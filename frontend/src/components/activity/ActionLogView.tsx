/**
 * Activity → History: the central action log (docs/ACTION_LOG.md).
 *
 * Filter chips per action group, a series and a trigger select and free
 * text; each row says what Sublarr did to which title and whether it can be
 * undone. The download history with its provider/score detail and rollback
 * stays one click away.
 */
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useActionLog, useActionLogFacets } from '@/hooks/useSystemApi'
import { HistoryPage } from '@/pages/History'
import type { ActionGroup } from '@/api/system/activity'
import { ActionLogRow, type UndoHandler } from './ActionLogRow'
import { GROUPS, TRIGGER_CHOICES } from './actionLogFormat'

const PER_PAGE = 50
const TEXT_DEBOUNCE_MS = 300

function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms)
    return () => clearTimeout(id)
  }, [value, ms])
  return debounced
}

function Chip({ id, active, label, onClick }: {
  id: string; active: boolean; label: string; onClick: () => void
}) {
  return (
    <button
      type="button"
      data-testid={`group-chip-${id}`}
      aria-pressed={active}
      onClick={onClick}
      className={`rounded-full border px-3 py-1 text-[13px] transition-colors ${
        active
          ? 'border-accent bg-accent font-semibold text-white'
          : 'border-border text-muted hover:text-foreground'
      }`}
    >
      {label}
    </button>
  )
}

const selectClass =
  'rounded-md border border-border bg-surface px-2.5 py-1.5 text-[13px] text-foreground'

export function ActionLogView({ onUndo, undoPending }: {
  onUndo?: UndoHandler
  /** Entries whose undo the server is still working on. */
  undoPending?: ReadonlySet<number>
}) {
  const { t } = useTranslation('activity')
  const [showDownloads, setShowDownloads] = useState(false)
  const [group, setGroup] = useState<ActionGroup | null>(null)
  const [series, setSeries] = useState('')
  const [trigger, setTrigger] = useState('all')
  const [text, setText] = useState('')
  const [page, setPage] = useState(1)
  const q = useDebounced(text.trim(), TEXT_DEBOUNCE_MS)

  // A changed filter starts again at page 1.
  useEffect(() => setPage(1), [group, series, trigger, q])

  const query = useMemo(() => {
    const [seriesId, instance] = series ? series.split('|') : []
    return {
      page,
      perPage: PER_PAGE,
      groups: group ? [group] : [],
      seriesId: seriesId ? Number(seriesId) : undefined,
      instanceName: series ? instance : undefined,
      triggers: TRIGGER_CHOICES[trigger] ?? [],
      q: q || undefined,
    }
  }, [page, group, series, trigger, q])

  const { data, isLoading, isError } = useActionLog(query)
  const { data: facets } = useActionLogFacets()

  if (showDownloads) {
    return (
      <div>
        <button
          type="button"
          data-testid="back-to-log"
          onClick={() => setShowDownloads(false)}
          className="mb-3 text-[13px] text-accent hover:underline"
        >
          {t('history.log.back_to_log')}
        </button>
        <HistoryPage />
      </div>
    )
  }

  const entries = data?.data ?? []
  const totalPages = data?.total_pages ?? 1
  const filtered = !!(group || series || trigger !== 'all' || q)

  return (
    <div data-testid="action-log-view">
      <div className="mb-2.5 flex flex-wrap gap-1.5">
        <Chip id="all" active={group === null} label={t('history.log.groups.all')} onClick={() => setGroup(null)} />
        {GROUPS.map((g) => (
          <Chip key={g} id={g} active={group === g} label={t(`history.log.groups.${g}`)} onClick={() => setGroup(g)} />
        ))}
      </div>

      <div className="mb-3 flex flex-wrap gap-2">
        <select
          data-testid="series-filter"
          aria-label={t('history.log.filters.series_label')}
          value={series}
          onChange={(e) => setSeries(e.target.value)}
          className={selectClass}
        >
          <option value="">{t('history.log.filters.all_series')}</option>
          {(facets?.series ?? []).map((s) => (
            <option key={`${s.series_id}|${s.instance_name ?? ''}`} value={`${s.series_id}|${s.instance_name ?? ''}`}>
              {s.title ?? `#${s.series_id}`}
            </option>
          ))}
        </select>
        <select
          data-testid="trigger-filter"
          aria-label={t('history.log.filters.trigger_label')}
          value={trigger}
          onChange={(e) => setTrigger(e.target.value)}
          className={selectClass}
        >
          <option value="all">{t('history.log.filters.all_triggers')}</option>
          <option value="automatic">{t('history.log.filters.only_automatic')}</option>
          <option value="manual">{t('history.log.filters.only_manual')}</option>
        </select>
        <input
          data-testid="text-filter"
          type="search"
          aria-label={t('history.log.filters.search_label')}
          placeholder={t('history.log.filters.search_placeholder')}
          value={text}
          onChange={(e) => setText(e.target.value)}
          className={`${selectClass} min-w-40 flex-1`}
        />
      </div>

      {isLoading ? (
        <div className="p-6 text-center text-muted">{t('history.log.loading')}</div>
      ) : isError ? (
        <div className="p-6 text-center text-error">{t('history.log.error')}</div>
      ) : entries.length === 0 ? (
        <div data-testid="action-log-empty" className="p-8 text-center text-[13px] text-muted">
          {filtered ? t('history.log.empty_filtered') : t('history.log.empty')}
        </div>
      ) : (
        entries.map((entry) => (
          <ActionLogRow
            key={entry.id}
            entry={entry}
            onUndo={onUndo}
            undoRunning={undoPending?.has(entry.id) ?? false}
          />
        ))
      )}

      {totalPages > 1 && (
        <div className="mt-3 flex items-center justify-center gap-2">
          <button type="button" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}
            className="rounded border border-border px-2.5 py-1 disabled:opacity-40">←</button>
          <span className="text-xs text-muted">
            {page} / {totalPages} ({data?.total ?? 0} {t('history.log.events')})
          </span>
          <button type="button" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}
            className="rounded border border-border px-2.5 py-1 disabled:opacity-40">→</button>
        </div>
      )}

      <button
        type="button"
        data-testid="downloads-link"
        onClick={() => setShowDownloads(true)}
        className="mt-3 text-[13px] text-accent hover:underline"
      >
        {t('history.log.downloads_link')}
      </button>
    </div>
  )
}
