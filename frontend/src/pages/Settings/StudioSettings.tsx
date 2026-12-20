import { AssistantAccess } from './AssistantAccess';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { SettingsDetailLayout } from '@/components/settings/SettingsDetailLayout';
import { Toggle } from '@/components/shared/Toggle';
import { useConfig, useUpdateConfig } from '@/hooks/useApi';
import { boolVal } from '@/lib/configUtils';

export default function StudioSettings() {
  const { t } = useTranslation('common');
  const config = useConfig();
  const update = useUpdateConfig();
  const enabled = boolVal(config.data, 'studio_enabled');
  return (
    <SettingsDetailLayout title={t('studio.title')}>
      <div className="rounded-xl border p-5 space-y-4 bg-[var(--bg-surface)] border-[var(--border)]">
        <div className="flex items-center justify-between gap-6">
          <strong>{t('studio.enable')}</strong>
          <Toggle
            label={t('studio.enable')}
            checked={enabled}
            disabled={!config.data || update.isPending}
            onChange={studio_enabled => update.mutate({ studio_enabled })}
          />
        </div>
        <p className="text-[var(--text-secondary)]">{t('studio.help')}</p>
        {(update.isError || config.isError) && <p role="alert">{t('studio.failed')}</p>}
        {enabled && (
          <Link className="inline-block font-semibold text-[var(--accent)]" to="/studio">
            {t('studio.open')} →
          </Link>
        )}
      </div>
      <AssistantAccess />
    </SettingsDetailLayout>
  );
}
