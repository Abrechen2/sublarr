/**
 * "Repair" block of the Health page: what Sublarr fixed in the last 30 days
 * (repair + cleanup actions of the action log), what failed and which fix is
 * the most frequent one. Data: GET /statistics/activity — no extra endpoint.
 */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Wrench } from 'lucide-react'
import { StatTile } from '@/components/statistics/primitives'
import { getActionStats, type ActionStatRow } from '@/api/system/statistics'

const REPAIR_GROUPS = new Set(['repair', 'cleanup'])
const TOP_ROWS = 5

export function RepairOverview() {
  const { t } = useTranslation('health')
  const { t: ta } = useTranslation('activity')
  const { data } = useQuery({
    queryKey: ['statistics', 'activity', '30d'],
    queryFn: () => getActionStats('30d'),
    staleTime: 60_000,
  })

  const rows: ActionStatRow[] = (data?.by_action ?? []).filter((r) => !r.legacy && REPAIR_GROUPS.has(r.group))
  const done = rows.reduce((sum, r) => sum + r.count - r.failed, 0)
  const failed = rows.reduce((sum, r) => sum + r.failed, 0)
  const top = [...rows].sort((a, b) => b.count - a.count)
  const label = (row: ActionStatRow) => ta(`history.log.summary.${row.action}`, { defaultValue: row.action })

  return (
    <section className="space-y-2" data-testid="health-repair">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-secondary">{t('repair.title')}</h2>
        <Link to="/repair" className="inline-flex items-center gap-1 text-xs text-accent hover:underline">
          <Wrench size={12} />
          {t('repair.open')}
        </Link>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
        <StatTile label={t('repair.fixed')} value={done} />
        <StatTile label={t('repair.failed')} value={failed} />
        <StatTile label={t('repair.most_frequent')} value={top[0] ? label(top[0]) : '—'} />
      </div>
      {top.length === 0 ? (
        <p className="text-xs text-muted">{t('repair.empty')}</p>
      ) : (
        <ul className="text-xs divide-y" style={{ borderColor: 'var(--border)' }}>
          {top.slice(0, TOP_ROWS).map((r) => (
            <li key={r.action} className="flex justify-between gap-3 py-1.5">
              <span className="text-foreground">{label(r)}</span>
              <span className="tabular-nums text-muted">
                {r.count}
                {r.failed > 0 && <span style={{ color: 'var(--error)' }}> · {t('repair.n_failed', { count: r.failed })}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-muted">{t('repair.hint')}</p>
    </section>
  )
}
