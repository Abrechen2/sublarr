import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { getUsageStatsLastPayload } from '@/api/system/usageStats'

/**
 * Shows exactly what usage statistics look like on the wire: install ID,
 * consent state and the verbatim JSON of the last payload that was sent.
 */
export function UsageStatsTransparency({ consent }: { consent: string }) {
  const { t } = useTranslation('common')
  const { data } = useQuery({
    queryKey: ['usage-stats-last-payload', consent],
    queryFn: getUsageStatsLastPayload,
  })

  return (
    <div className="mt-3 space-y-2" data-testid="usage-stats-transparency">
      <p className="text-xs text-muted" data-testid="usage-stats-status">
        {consent === 'granted'
          ? t('usageStats.transparency.statusOn')
          : t('usageStats.transparency.statusOff')}
      </p>
      <p className="text-xs">
        <span className="text-muted">{t('usageStats.transparency.installId')}: </span>
        <code data-testid="usage-stats-install-id">{data?.install_id ?? '…'}</code>
      </p>
      <p className="text-xs text-muted">{t('usageStats.transparency.lastPayload')}</p>
      {data?.last_payload ? (
        <>
          {data.sent_at && (
            <p className="text-xs text-muted" data-testid="usage-stats-sent-at">
              {t('usageStats.transparency.sentAt', { when: data.sent_at })}
            </p>
          )}
          <pre
            className="text-xs overflow-auto rounded p-2"
            style={{ background: 'var(--bg-surface)', maxHeight: 280 }}
            data-testid="usage-stats-last-payload"
          >
            {JSON.stringify(data.last_payload, null, 2)}
          </pre>
        </>
      ) : (
        <p className="text-xs text-muted" data-testid="usage-stats-no-payload">
          {t('usageStats.transparency.none')}
        </p>
      )}
    </div>
  )
}
