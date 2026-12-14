/**
 * "Repair" block of the Health page: what Sublarr repaired and cleaned up in the
 * last 30 days (repair + cleanup actions of the action log) and what failed, with
 * the same definitions as the statistics page. The period is fixed at 30 days
 * because this endpoint is read for that range only. Data: GET /statistics/activity.
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { Wrench } from 'lucide-react';
import { StatTile } from '@/components/statistics/primitives';
import { getActionStats, type ActionStatRow } from '@/api/system/statistics';
import { summarizeRepairCleanup } from '@/lib/repairCleanup';

const TOP_ROWS = 5;

export function RepairOverview() {
  const { t } = useTranslation('health');
  const { t: ta } = useTranslation('activity');
  const { data, isError, isLoading, refetch } = useQuery({
    queryKey: ['statistics', 'activity', '30d'],
    queryFn: () => getActionStats('30d'),
    staleTime: 60_000,
  });

  const { repaired, cleaned, failed, rows } = summarizeRepairCleanup(data);
  const label = (row: ActionStatRow) =>
    ta(`history.log.summary.${row.action}`, { defaultValue: row.action });

  return (
    <section className="space-y-2" data-testid="health-repair">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-secondary">{t('repair.title')}</h2>
        <Link
          to="/repair"
          className="inline-flex items-center gap-1 text-xs text-accent hover:underline"
        >
          <Wrench size={12} />
          {t('repair.open')}
        </Link>
      </div>
      {isError ? (
        <p
          role="alert"
          data-testid="health-repair-error"
          className="flex flex-wrap items-center gap-2 text-xs text-error"
        >
          {t('repair.load_failed')}
          <button
            onClick={() => void refetch()}
            className="rounded border border-border px-2 py-0.5 text-[11px] text-foreground"
          >
            {t('repair.retry')}
          </button>
        </p>
      ) : isLoading ? (
        <p className="text-xs text-muted">{t('repair.loading')}</p>
      ) : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
            <StatTile label={t('repair.fixed')} value={repaired} />
            <StatTile label={t('repair.cleaned')} value={cleaned} />
            <StatTile label={t('repair.failed')} value={failed} />
          </div>
          {rows.length === 0 ? (
            <p className="text-xs text-muted">{t('repair.empty')}</p>
          ) : (
            <ul className="text-xs divide-y" style={{ borderColor: 'var(--border)' }}>
              {rows.slice(0, TOP_ROWS).map(r => (
                <li key={r.action} className="flex justify-between gap-3 py-1.5">
                  <span className="text-foreground">{label(r)}</span>
                  <span className="tabular-nums text-muted">
                    {r.count}
                    {r.failed > 0 && (
                      <span style={{ color: 'var(--error)' }}>
                        {' '}
                        · {t('repair.n_failed', { count: r.failed })}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <p className="text-xs text-muted">
        {t('repair.hint')}{' '}
        <Link to="/statistics#repair-cleanup" className="text-accent underline">
          {t('repair.more')}
        </Link>
      </p>
    </section>
  );
}
