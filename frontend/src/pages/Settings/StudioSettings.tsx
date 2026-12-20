import { useState } from 'react';
import { StudioProfiles } from './StudioProfiles';
import { AssistantAccess } from './AssistantAccess';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { SettingsDetailLayout } from '@/components/settings/SettingsDetailLayout';
import { Toggle } from '@/components/shared/Toggle';
import { useConfig, useUpdateConfig } from '@/hooks/useApi';
import { boolVal } from '@/lib/configUtils';

export default function StudioSettings() {
  const { t } = useTranslation('common');
  const [publishing, setPublishing] = useState(
    () => localStorage.getItem('studio.publishing') === 'yes'
  );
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
      {enabled && <StudioProfiles />}
      {enabled && (
        <div className="rounded-xl border border-border p-5 bg-surface flex items-center justify-between gap-6">
          <label htmlFor="studio-publishing" className="text-sm">
            {t('studio.showPublishing')}
          </label>
          <input
            id="studio-publishing"
            type="checkbox"
            checked={publishing}
            onChange={event => {
              localStorage.setItem('studio.publishing', event.target.checked ? 'yes' : 'no');
              setPublishing(event.target.checked);
            }}
          />
        </div>
      )}
      <AssistantAccess />
    </SettingsDetailLayout>
  );
}
