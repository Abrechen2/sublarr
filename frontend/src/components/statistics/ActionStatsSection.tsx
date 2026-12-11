/**
 * What Sublarr did in the range, from the action log: a tile per category,
 * actions per day stacked by category, who started them, and a table of every
 * action with its triggers. Old rows without an action keep their old type.
 */
import { useTranslation } from 'react-i18next'
import type { ActionStats, ActionStatRow } from '@/api/client'
import { ACTION_CATEGORIES } from '@/lib/actionCategories'
import { CategoryPill } from '@/components/shared/CategoryPill'
import { ActionGroupChart } from '@/components/statistics/ActionGroupChart'
import { asCategory } from '@/components/statistics/format'

/** Column order of the trigger breakdown; "unknown" = rows from before triggers were kept. */
const TRIGGER_ORDER = ['schedule', 'automation', 'webhook', 'manual', 'unknown'] as const

function fmt(n: number): string {
  return n.toLocaleString()
}

export function ActionStatsSection({ data }: { data: ActionStats | undefined }) {
  const { t } = useTranslation('statistics')
  const { t: ta } = useTranslation('activity')
  const { t: tc } = useTranslation('common')

  const triggerLabel = (trigger: string) =>
    trigger === 'unknown'
      ? t('actions.trigger_unknown')
      : ta(`history.log.triggers.${trigger}`, { defaultValue: trigger })
  const actionLabel = (row: ActionStatRow) =>
    row.legacy
      ? t('actions.legacy_type', { type: row.action })
      : ta(`history.log.summary.${row.action}`, { defaultValue: row.action })

  if (!data || data.total === 0) {
    return <p className="text-xs text-muted">{t('actions.empty')}</p>
  }

  const groups = ACTION_CATEGORIES.filter((g) => (data.by_group[g] ?? 0) > 0)

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-2">
        <div className="rounded-lg p-3 bg-surface border border-border">
          <div className="text-[11px] uppercase tracking-wide text-muted">{t('actions.total')}</div>
          <div className="text-xl font-semibold mt-0.5 text-foreground">{fmt(data.total)}</div>
          {data.failed > 0 && (
            <div className="text-[11px] mt-0.5 text-error">
              {t('actions.failed_count', { count: data.failed })}
            </div>
          )}
        </div>
        {groups.map((g) => (
          <div key={g} className="rounded-lg p-3 bg-surface border border-border" data-testid={`group-${g}`}>
            <CategoryPill category={g} />
            <div className="text-xl font-semibold mt-1 text-foreground">{fmt(data.by_group[g] ?? 0)}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <div className="lg:col-span-2 rounded-lg p-3 bg-surface border border-border">
          <div className="text-[11px] uppercase tracking-wide text-muted mb-1">{t('actions.per_day')}</div>
          <ActionGroupChart
            dates={data.daily.dates}
            groups={data.daily.groups}
            labelOf={(g) => tc(`categories.${g}`, { defaultValue: g })}
            emptyLabel={t('no_data')}
          />
        </div>
        <div className="rounded-lg p-3 bg-surface border border-border">
          <div className="text-[11px] uppercase tracking-wide text-muted mb-2">{t('actions.by_trigger')}</div>
          <ul className="space-y-1.5 text-xs">
            {TRIGGER_ORDER.filter((tr) => (data.by_trigger[tr] ?? 0) > 0).map((tr) => (
              <li key={tr} className="flex items-center justify-between gap-2" data-testid={`trigger-${tr}`}>
                <span className="text-secondary">{triggerLabel(tr)}</span>
                <span className="font-medium text-foreground tabular-nums">{fmt(data.by_trigger[tr] ?? 0)}</span>
              </li>
            ))}
          </ul>
          <p className="text-[11px] text-muted mt-3">{t('actions.trigger_hint')}</p>
        </div>
      </div>

      <div className="rounded-lg bg-surface border border-border overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-muted uppercase text-[10px] border-b border-border">
              <th className="text-left px-3 py-2">{t('actions.action')}</th>
              <th className="text-left px-3 py-2">{t('actions.category')}</th>
              <th className="text-right px-3 py-2">{t('actions.count')}</th>
              {TRIGGER_ORDER.map((tr) => (
                <th key={tr} className="text-right px-3 py-2">{triggerLabel(tr)}</th>
              ))}
              <th className="text-right px-3 py-2">{t('actions.failed')}</th>
            </tr>
          </thead>
          <tbody>
            {data.by_action.map((row) => (
              <tr key={`${row.legacy ? 'legacy:' : ''}${row.action}`} className="border-b border-border">
                <td className="px-3 py-1.5 text-foreground">{actionLabel(row)}</td>
                <td className="px-3 py-1.5"><CategoryPill category={asCategory(row.group)} /></td>
                <td className="px-3 py-1.5 text-right text-foreground font-medium tabular-nums">{fmt(row.count)}</td>
                {TRIGGER_ORDER.map((tr) => (
                  <td key={tr} className="px-3 py-1.5 text-right text-secondary tabular-nums">
                    {row.triggers[tr] ? fmt(row.triggers[tr]) : '–'}
                  </td>
                ))}
                <td className={`px-3 py-1.5 text-right tabular-nums ${row.failed ? 'text-error' : 'text-secondary'}`}>
                  {row.failed ? fmt(row.failed) : '–'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
