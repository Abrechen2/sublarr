import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useProviderLeaderboard } from '@/hooks/useProvidersApi'

const WINDOWS = [30, 90, 365] as const

/** Providers ranked by the subtitles that stayed (Forgejo #7). */
export function ProviderLeaderboard() {
  const { t } = useTranslation('settings')
  const [days, setDays] = useState<number>(90)
  const { data, isLoading, isError } = useProviderLeaderboard(days)
  const rows = data?.providers ?? []

  return (
    <details className="mb-4 rounded-md border border-border bg-surface" data-testid="provider-leaderboard">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
        {t('providers_collection.leaderboard_title')}
      </summary>
      <div className="px-3 pb-3">
        <p className="mb-2 text-xs text-muted">{t('providers_collection.leaderboard_hint')}</p>
        <label className="mb-2 flex items-center gap-2 text-xs">
          {t('providers_collection.leaderboard_window')}
          <select
            className="rounded border border-border bg-page px-2 py-1"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            aria-label={t('providers_collection.leaderboard_window')}
          >
            {WINDOWS.map((d) => (
              <option key={d} value={d}>{t('providers_collection.leaderboard_days', { count: d })}</option>
            ))}
          </select>
        </label>
        {isLoading && <p className="text-xs text-muted">{t('providers_collection.leaderboard_loading')}</p>}
        {isError && <p className="text-xs text-error">{t('providers_collection.leaderboard_error')}</p>}
        {!isLoading && !isError && rows.length === 0 && (
          <p className="text-xs text-muted">{t('providers_collection.leaderboard_empty')}</p>
        )}
        {rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-xs tabular-nums">
              <thead>
                <tr className="text-left text-muted">
                  <th className="py-1 pr-3">#</th>
                  <th className="py-1 pr-3">{t('providers_collection.leaderboard_provider')}</th>
                  <th className="py-1 pr-3 text-right">{t('providers_collection.leaderboard_downloads')}</th>
                  <th className="py-1 pr-3 text-right">{t('providers_collection.leaderboard_in_use')}</th>
                  <th className="py-1 pr-3 text-right">{t('providers_collection.leaderboard_score')}</th>
                  <th className="py-1 text-right">{t('providers_collection.leaderboard_ass')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.provider} className="border-t border-border">
                    <td className="py-1 pr-3">{r.rank}</td>
                    <td className="py-1 pr-3 font-medium">{r.provider}</td>
                    <td className="py-1 pr-3 text-right">{r.downloads}</td>
                    <td className="py-1 pr-3 text-right">
                      {r.in_use} ({Math.round(r.in_use_share * 100)}%)
                    </td>
                    <td className="py-1 pr-3 text-right">{r.avg_score}</td>
                    <td className="py-1 text-right">{Math.round(r.ass_share * 100)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </details>
  )
}
