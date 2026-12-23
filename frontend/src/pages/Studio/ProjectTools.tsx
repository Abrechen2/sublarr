import { lazy, Suspense, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Project } from './index';
import { time, visible, type Cue } from './document';
import { cleanDraft } from './cleanDraft';

const Media = lazy(() =>
  import('@/components/tracks/TrackPanel').then(m => ({ default: m.TrackPanel }))
);

export function StudioMedia({
  project,
  importFile,
}: {
  project: Project;
  importFile: (path: string) => Promise<void>;
}) {
  const { t } = useTranslation('common');
  const [loading, setLoading] = useState(false);
  return (
    <>
      <p className="st-hint">{t('studio.projectTracks')}</p>
      {project.episodeId != null && (
        <>
          <h3>{t('studio.libraryTracks')}</h3>
          <p className="st-hint">{t('studio.liveFiles')}</p>
          <fieldset disabled={loading}>
            <Suspense fallback={t('studio.loading')}>
              <Media
                episodeId={project.episodeId}
                expectedVideo={project.video}
                instance={project.instance}
                onOpenEditor={async path => {
                  if (loading) return;
                  setLoading(true);
                  try {
                    await importFile(path);
                  } finally {
                    setLoading(false);
                  }
                }}
              />
            </Suspense>
          </fieldset>
        </>
      )}
    </>
  );
}

export function DraftActions({ cues, apply }: { cues: Cue[]; apply: (rows: Cue[]) => void }) {
  const { t } = useTranslation('common');
  const [trim, spaces] = useState(true);
  const [gap, fixGap] = useState(false);
  const [plan, preview] = useState<ReturnType<typeof cleanDraft>>();
  return (
    <div className="st-box">
      <p className="st-hint">{t('studio.draftOnly')}</p>
      <div className="st-row">
        <label>
          <input
            type="checkbox"
            checked={trim}
            onChange={e => {
              spaces(e.target.checked);
              preview(undefined);
            }}
          />
          {t('studio.trimSpaces')}
        </label>
        <label>
          <input
            type="checkbox"
            checked={gap}
            onChange={e => {
              fixGap(e.target.checked);
              preview(undefined);
            }}
          />
          {t('studio.shortOverlap')}
        </label>
        <button disabled={!trim && !gap} onClick={() => preview(cleanDraft(cues, trim, gap))}>
          {t('studio.plan')}
        </button>
      </div>
      {plan && plan.source === cues && (
        <>
          <div className="st-scroll">
            {plan.changes.map(i => (
              <p key={i}>
                {i + 1} · {time(cues[i].end)} → {time(plan.rows[i].end)} ·{' '}
                <bdi>{JSON.stringify(visible(cues[i].text))}</bdi> →{' '}
                <bdi>{JSON.stringify(visible(plan.rows[i].text))}</bdi>
              </p>
            ))}
          </div>
          <button
            className="primary"
            disabled={!plan.changes.length}
            onClick={() => {
              apply(plan.rows);
              preview(undefined);
            }}
          >
            {t('studio.applyDraft')} ({plan.changes.length})
          </button>
        </>
      )}
    </div>
  );
}
