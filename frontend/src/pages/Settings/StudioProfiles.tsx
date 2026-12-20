import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/core';

type Preset = { provider: string; label: string; model: string };
type Settings = { mode: string; recommended: string; profiles: Preset[]; providers: string[] };
const endpoint = '/studio/profiles';
const field = 'rounded-md border border-border bg-surface px-3 py-2 min-w-0';
export function StudioProfiles() {
  const { t } = useTranslation('common');
  const client = useQueryClient();
  const [draft, setDraft] = useState<Settings>();
  const query = useQuery({
    queryKey: [endpoint],
    queryFn: async () => (await api.get<Settings>(endpoint)).data,
  });
  const save = useMutation({
    mutationFn: async ({ mode, profiles }: Settings) =>
      (await api.put<Settings>(endpoint, { mode, profiles })).data,
    onSuccess: data => {
      client.setQueryData([endpoint], data);
      setDraft(undefined);
      void client.invalidateQueries({ queryKey: ['studio', 'models'] });
    },
  });
  const data = draft ?? query.data;
  if (!data) return query.isError ? <p role="alert">{t('studio.failed')}</p> : null;
  const patch = (i: number, values: Partial<Preset>) =>
    setDraft({
      ...data,
      profiles: data.profiles.map((row, n) => (n === i ? { ...row, ...values } : row)),
    });
  return (
    <details className="rounded-xl border border-border p-5 bg-surface">
      <summary className="cursor-pointer font-semibold">{t('studio.profiles')}</summary>
      <form
        onSubmit={e => {
          e.preventDefault();
          save.mutate(data);
        }}
      >
        <fieldset disabled={save.isPending} className="space-y-3 mt-4">
          <label className="flex items-center flex-wrap gap-3">
            {t('studio.capacity')}
            <select
              className={field}
              value={data.mode}
              onChange={e => setDraft({ ...data, mode: e.target.value })}
            >
              {['auto', 'eco', 'standard', 'performance'].map(mode => (
                <option key={mode} value={mode}>
                  {t(`studio.capacity_${mode}`)}
                  {mode === 'auto' ? ' · ' + t(`studio.capacity_${data.recommended}`) : ''}
                </option>
              ))}
            </select>
          </label>
          <p className="text-sm text-muted">
            {t(`studio.limits_${data.mode === 'auto' ? data.recommended : data.mode}`)}
          </p>
          <p className="text-sm">{t('studio.profileHint')}</p>
          {data.profiles.map((row, i) => (
            <div key={i} className="grid gap-2 sm:grid-cols-[1fr_auto_1fr_auto]">
              <input
                aria-label={t('studio.profileName')}
                placeholder={t('studio.profileName')}
                className={field}
                required
                maxLength={48}
                value={row.label}
                onChange={e => patch(i, { label: e.target.value })}
              />
              <select
                aria-label={t('studio.providerChoice')}
                className={field}
                value={row.provider}
                onChange={e => patch(i, { provider: e.target.value })}
              >
                {data.providers.map(p => (
                  <option key={p}>{p}</option>
                ))}
              </select>
              <input
                aria-label={t('studio.modelId')}
                placeholder={t('studio.modelId')}
                className={field}
                required
                maxLength={120}
                value={row.model}
                onChange={e => patch(i, { model: e.target.value })}
              />
              <button
                type="button"
                onClick={() =>
                  setDraft({ ...data, profiles: data.profiles.filter((_, n) => n !== i) })
                }
              >
                {t('studio.removeProfile')}
              </button>
            </div>
          ))}
          <div className="flex flex-wrap gap-3">
            <button
              className={field}
              type="button"
              disabled={data.profiles.length >= 24}
              onClick={() =>
                setDraft({
                  ...data,
                  profiles: [...data.profiles, { provider: 'ollama', label: '', model: '' }],
                })
              }
            >
              {t('studio.addProfile')}
            </button>
            <button className={field + ' text-accent disabled:opacity-50'} disabled={!draft}>
              {t('studio.saveProfiles')}
            </button>
            {draft && (
              <button
                type="button"
                onClick={() => {
                  save.reset();
                  setDraft(undefined);
                }}
              >
                {t('studio.discardProfiles')}
              </button>
            )}
          </div>
          {save.isError && <p role="alert">{t('studio.profileError')}</p>}
          {save.isSuccess && !draft && <p role="status">{t('studio.profilesSaved')}</p>}
        </fieldset>
      </form>
    </details>
  );
}
