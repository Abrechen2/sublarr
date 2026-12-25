import './analysis.css';
import { useQuery } from '@tanstack/react-query';
import { useState, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { fetchSpeech, fetchScenes } from '@/api/system/tools';
import { api } from '@/api/core';
import type { Model } from './drafts';
import { time, visible, editDialogue } from './document';
import { Proofread } from './Proofread';
import type { Track } from './workspace';
import { analyze, type Notice } from './analysis';

export function useEvidence(video: string | undefined, audio: number) {
  const speech = useQuery({
    queryKey: ['studio', 'speech', video, audio],
    enabled: false,
    retry: false,
    queryFn: () => fetchSpeech(video!, audio),
  });
  const scenes = useQuery({
    queryKey: ['studio', 'scenes', video],
    enabled: false,
    retry: false,
    queryFn: () => fetchScenes(video!),
  });
  const evidence = useMemo(
    () => ({
      speech:
        !speech.isError && speech.data?.available
          ? speech.data.segments.map(x => ({
              start: Math.round(x.start * 1000),
              end: Math.round(x.end * 1000),
            }))
          : undefined,
      scenes:
        !scenes.isError && scenes.data?.available
          ? scenes.data.scenes.map(x => Math.round(x * 1000))
          : undefined,
    }),
    [speech.data, scenes.data, speech.isError, scenes.isError]
  );
  return { speech, scenes, evidence };
}

export function Report({
  report,
  jump,
  addGap,
}: {
  report: ReturnType<typeof analyze>;
  addGap?: (row: Notice) => void;
  jump?: (row: Notice) => void;
}) {
  const { t } = useTranslation('common');
  const [filter, set] = useState('');
  const [limit, more] = useState(40);
  const { notices } = report;
  const counts = useMemo(() => {
    const map = new Map<string, number>();
    for (const n of notices) map.set(n.code, (map.get(n.code) ?? 0) + 1);
    return map;
  }, [notices]);
  const code = counts.has(filter) ? filter : '';
  const rows = useMemo(
    () => (code ? notices.filter(r => r.code === code) : notices),
    [code, notices]
  );
  return (
    <div className="qa-report">
      <div className="qa-summary">
        <strong>
          {report.total} {t('studio.lines')}
        </strong>
        {report.checked && report.compared > 0 ? (
          <span>
            {t('studio.coverage')} {report.compared - report.missing} / {report.compared}
          </span>
        ) : (
          <small>{t('studio.noReference')}</small>
        )}
        <select
          aria-label={t('studio.analysisFilter')}
          value={code}
          onChange={e => {
            set(e.target.value);
            more(40);
          }}
        >
          <option value="">
            {t('studio.findings')} ({notices.length})
          </option>
          {Array.from(counts, ([key, count]) => (
            <option key={key} value={key}>
              {t(`studio.${key}`)} ({count})
            </option>
          ))}
        </select>
      </div>
      {!notices.length && <p>{t('studio.cleanAnalysis')}</p>}
      <div className="qa-list">
        {rows.slice(0, limit).map((n, i) => (
          <div className="qa-result" key={i}>
            <button disabled={!jump} onClick={() => jump?.(n)}>
              <time>{time(n.start)}</time>
              <strong>
                {t(`studio.${n.code}`)} {n.delta && n.delta + ' ms'}
              </strong>
              <bdi>{n.text || time(n.end)}</bdi>
            </button>
            {addGap && (n.code === 'missingLine' || n.code === 'speechGap') && (
              <button onClick={() => addGap(n)}>{t('studio.addGap')}</button>
            )}
          </div>
        ))}
        {rows.length > limit && (
          <button onClick={() => more(limit + 40)}>{t('studio.moreAnalysis')}</button>
        )}
      </div>
    </div>
  );
}

export function ModelReview({
  source,
  track,
  i,
  apply,
}: {
  source: Track;
  track: Track;
  i: number;
  apply: (v: string) => void;
}) {
  const { t } = useTranslation('common');
  const models = useQuery({
    queryKey: ['studio', 'models'],
    queryFn: async () =>
      (await api.get<{ speech: Model[]; translation: Model[] }>('/studio/models')).data,
  });
  const target = track.doc.cues[i];
  const original = source.doc.cues;
  const match = original.findIndex(c =>
    target.from && track.parent === source.id
      ? c.id === target.from
      : c.start < target.end && c.end > target.start
  );
  const options = models.data?.translation.filter(m => m.reviewer) ?? [];
  if (match < 0 || !source.lang || !track.lang || target.locked) return null;
  if (!options.length) return <small>{t('studio.noReviewer')}</small>;
  return (
    <div>
      <p dir="auto">
        {source.lang} · {visible(original[match].text)}
      </p>
      <Proofread
        key={JSON.stringify([track.id, source.id, i, target.text, track.lang, source.lang])}
        models={options}
        cues={original}
        i={match}
        source={source.lang}
        target={track.lang}
        draft={visible(target.text)}
        use={text => apply(editDialogue(target.text, text))}
      />
    </div>
  );
}
