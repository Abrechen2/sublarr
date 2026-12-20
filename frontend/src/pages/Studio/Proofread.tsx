import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/core';
import { type Model, targetAddress } from './drafts';
import { type Cue, visible } from './document';

type Check = { category: string; reason: string; suggestion: string };
export function Proofread({
  models,
  cues,
  i,
  source,
  target,
  draft,
  use,
}: {
  models: Model[];
  cues: Cue[];
  i: number;
  source: string;
  target: string;
  draft: string;
  use: (text: string) => void;
}) {
  const { t, i18n } = useTranslation('common');
  const [id, select] = useState('');
  const [approval, allow] = useState('');
  const model = models.find(m => m.id === id) ?? models[0];
  const addr = JSON.stringify(targetAddress(model));
  const line = (index: number) => visible(cues[index]?.text ?? '');
  const review = useMutation({
    mutationFn: async () =>
      (
        await api.post<Check>(
          '/studio/review',
          {
            backend: model.id,
            source,
            target,
            sourceLine: line(i),
            draft,
            before: line(i - 1),
            after: line(i + 1),
            ui: i18n.language.startsWith('de') ? 'de' : 'en',
            approved_target: model.local ? undefined : JSON.parse(approval),
          },
          { timeout: 120000 }
        )
      ).data,
  });
  const result = review.data;
  return (
    <details>
      <summary className="cursor-pointer">{t('studio.proofread')}</summary>
      <div className="st-row">
        <select
          aria-label={t('studio.reviewer')}
          value={model.id}
          disabled={review.isPending}
          onChange={e => {
            select(e.target.value);
            allow('');
            review.reset();
          }}
        >
          {models.map(m => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </select>
        <small>{t('studio.reviewCost')}</small>
        {!model.local && (
          <label>
            <input
              type="checkbox"
              checked={approval === addr}
              onChange={e => allow(e.target.checked ? addr : '')}
            />{' '}
            {t('studio.approveTarget')} · {model.host || t(`studio.${model.destination}`)}
          </label>
        )}
        <button
          type="button"
          disabled={review.isPending || (!model.local && approval !== addr)}
          onClick={() => review.mutate()}
        >
          {t(review.isPending ? 'studio.checkingLine' : 'studio.checkLine')}
        </button>
      </div>
      {review.isError && <p role="alert">{t('studio.modelError')}</p>}
      {result && (
        <div role="status">
          <strong>{t(`studio.verdict_${result.category}`)}</strong> · {result.reason}
          {result.suggestion && result.suggestion !== draft && (
            <>
              <p dir="auto">{result.suggestion}</p>
              <button type="button" onClick={() => use(result.suggestion)}>
                {t('studio.useCorrection')}
              </button>
            </>
          )}
        </div>
      )}
    </details>
  );
}
