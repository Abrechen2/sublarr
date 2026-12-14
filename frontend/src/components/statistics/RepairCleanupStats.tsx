/**
 * "Repair & cleanup" view: what Sublarr repaired, cleaned up and failed at, kept
 * apart by period (chosen range), totals since the start and a snapshot of the last
 * scan. Counts are actions of the action log: one action may cover several files.
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import type { StatRange } from '@/api/client';
import { getDuplicateDialogue } from '@/api/system/repair';
import { getActionStats } from '@/api/system/statistics';
import { groupKind } from '@/components/repair/DuplicateDialogueGroup';
import { ForeignTrackCleanupCard } from '@/components/statistics/ForeignTrackCleanupCard';
import { StatTile } from '@/components/statistics/primitives';
import { summarizeRepairCleanup } from '@/lib/repairCleanup';

const TOP_ROWS = 6;

export function RepairCleanupStats({ range }: { range: StatRange }) {
  const { t } = useTranslation('statistics');
  const { t: ta } = useTranslation('activity');
  const actions = useQuery({
    queryKey: ['statistics', 'activity', range],
    queryFn: () => getActionStats(range),
    staleTime: 60_000,
  });
  const scan = useQuery({
    queryKey: ['repair-duplicate-dialogue'],
    queryFn: getDuplicateDialogue,
    staleTime: 60_000,
  });
  const totals = summarizeRepairCleanup(actions.data);
  const loadError = (testId: string, retry: () => void) => (
    <p
      role="alert"
      data-testid={testId}
      className="m-0 flex flex-wrap items-center gap-2 text-xs text-error"
    >
      {t('repair_cleanup.load_failed')}
      <button
        onClick={retry}
        className="rounded border border-border px-2 py-0.5 text-[11px] text-foreground"
      >
        {t('repair_cleanup.retry')}
      </button>
    </p>
  );
  const rangeLabel = t(`range.${range}`);

  const kinds = { suggested: 0, manual: 0, locked: 0 };
  for (const g of scan.data?.groups ?? []) kinds[groupKind(g)] += 1;

  return (
    <div className="space-y-4" data-testid="repair-cleanup-stats">
      <div className="space-y-2">
        <h3 className="m-0 text-xs font-semibold text-foreground">
          {t('repair_cleanup.period')}{' '}
          <span className="font-normal text-muted">· {rangeLabel}</span>
        </h3>
        {actions.isError ? (
          loadError('repair-period-error', () => void actions.refetch())
        ) : actions.isLoading ? (
          <p className="m-0 text-xs text-muted">{t('repair_cleanup.loading')}</p>
        ) : (
          <>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
              <StatTile
                label={t('repair_cleanup.repaired')}
                value={totals.repaired.toLocaleString()}
                sub={t('repair_cleanup.repaired_sub')}
              />
              <StatTile
                label={t('repair_cleanup.cleaned')}
                value={totals.cleaned.toLocaleString()}
                sub={t('repair_cleanup.cleaned_sub')}
              />
              <StatTile
                label={t('repair_cleanup.failed')}
                value={totals.failed.toLocaleString()}
                sub={t('repair_cleanup.failed_sub')}
              />
            </div>
            {totals.rows.length === 0 ? (
              <p className="m-0 text-xs text-muted">
                {t('repair_cleanup.empty', { range: rangeLabel })}
              </p>
            ) : (
              <ul className="m-0 list-none divide-y divide-border p-0 text-xs">
                {totals.rows.slice(0, TOP_ROWS).map(r => (
                  <li key={r.action} className="flex justify-between gap-3 py-1.5">
                    <span className="text-foreground">
                      {ta(`history.log.summary.${r.action}`, { defaultValue: r.action })}
                    </span>
                    <span className="tabular-nums text-muted">
                      {r.count}
                      {r.failed > 0 && (
                        <span style={{ color: 'var(--error)' }}>
                          {' '}
                          · {t('repair_cleanup.n_failed', { count: r.failed })}
                        </span>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        <p className="m-0 text-[11px] text-muted">{t('repair_cleanup.definition')}</p>
      </div>

      <div className="space-y-2">
        <h3 className="m-0 text-xs font-semibold text-foreground">
          {t('repair_cleanup.since_start')}{' '}
          <span className="font-normal text-muted">· {t('repair_cleanup.since_start_note')}</span>
        </h3>
        <ForeignTrackCleanupCard />
      </div>

      <div className="space-y-2">
        <h3 className="m-0 text-xs font-semibold text-foreground">
          {t('repair_cleanup.snapshot')}
        </h3>
        {scan.isError ? (
          loadError('repair-snapshot-error', () => void scan.refetch())
        ) : scan.isLoading ? (
          <p className="m-0 text-xs text-muted">{t('repair_cleanup.loading')}</p>
        ) : scan.data?.scanned ? (
          <>
            <p className="m-0 text-[11px] text-muted">
              {t('repair_cleanup.snapshot_when', {
                when: scan.data.finished_at
                  ? new Date(scan.data.finished_at).toLocaleString()
                  : '—',
              })}
            </p>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
              <StatTile
                label={t('repair_cleanup.groups_total')}
                value={scan.data.count.toLocaleString()}
              />
              <StatTile
                label={t('repair_cleanup.groups_suggested')}
                value={kinds.suggested.toLocaleString()}
              />
              <StatTile
                label={t('repair_cleanup.groups_manual')}
                value={kinds.manual.toLocaleString()}
              />
              <StatTile
                label={t('repair_cleanup.groups_locked')}
                value={kinds.locked.toLocaleString()}
              />
            </div>
          </>
        ) : (
          <p className="m-0 text-xs text-muted">{t('repair_cleanup.snapshot_none')}</p>
        )}
        <Link
          to="/repair/duplicate-dialogue"
          className="inline-block text-xs text-[var(--accent)] underline"
        >
          {t('repair_cleanup.open_tool')}
        </Link>
      </div>
    </div>
  );
}
