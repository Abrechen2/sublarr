import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Languages, Mic, X, Check } from 'lucide-react';
import { api } from '@/api/core';
import { speechDraft, translateDraft, type Model, type Draft } from './drafts';
import { visible, time, type Cue } from './document';
import type { Project } from './index';

type Props = {
  project: Project;
  index: number;
  cues: Cue[];
  audio: number;
  close: () => void;
  apply: (draft: Draft) => void;
};
export function Assistant({ project, index, cues, audio, close, apply }: Props) {
  const { t } = useTranslation('common');
  const dialog = useRef<HTMLDialogElement>(null);
  const controller = useRef<AbortController | null>(null);
  const [speech, setSpeech] = useState(!!project.video && !visible(cues[index].text).trim());
  const [track, setTrack] = useState(audio);
  const [vad, setVad] = useState(true);
  const [scope, setScope] = useState(speech ? 'minute' : 'line');
  const [backend, setBackend] = useState('');
  const [spoken, setSpoken] = useState('ja');
  const [source, setSource] = useState(/[ぁ-んァ-ン]/.test(cues[index].text) ? 'ja' : 'en');
  const [target, setTarget] = useState('de');
  const [draft, setDraft] = useState<Draft>();
  const [error, setError] = useState('');
  const [progress, setProgress] = useState<number>();
  const [reviewOnly, setReviewOnly] = useState(false);
  const { data, isLoading, isError } = useQuery({
    queryKey: ['studio', 'models'],
    queryFn: async () =>
      (await api.get<{ speech: Model[]; translation: Model[] }>('/studio/models')).data,
    retry: false,
  });
  const models = (speech ? data?.speech : data?.translation) ?? [];
  const model = models.find(m => m.id === backend) ?? models[0];
  const language = speech ? spoken : source;
  const valid =
    /^[a-z]{2,3}$/.test(language) && (speech || (/^[a-z]{2,3}$/.test(target) && source !== target));
  const running = progress !== undefined;
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => {
      controller.current?.abort();
      el.close();
    };
  }, []);
  function stop() {
    controller.current?.abort();
    setProgress(undefined);
  }
  function switchMode(value: boolean) {
    if (value === speech) return;
    setSpeech(value);
    setBackend('');
    setError('');
    setScope(value ? 'minute' : 'line');
  }
  async function start() {
    if (!model || !valid) return;
    const job = new AbortController();
    controller.current = job;
    setProgress(0);
    setError('');
    setReviewOnly(false);
    const params = {
      model,
      cues,
      index,
      source: language,
      whole: scope === 'all',
      signal: job.signal,
      progress: (v: number) => {
        if (!job.signal.aborted) setProgress(v);
      },
    };
    try {
      const result = speech
        ? await speechDraft(params, project.video!, track, vad, scope === 'minute')
        : await translateDraft(params, target);
      if (!job.signal.aborted) setDraft(result);
    } catch (e) {
      if (!job.signal.aborted)
        setError(
          e instanceof Error && e.message === 'silent' ? t('studio.silent') : t('studio.modelError')
        );
    } finally {
      if (!job.signal.aborted) setProgress(undefined);
    }
  }
  function lang(label: string, value: string, set: (v: string) => void) {
    return (
      <label>
        {label}
        <input
          list="studio-languages"
          maxLength={3}
          value={value}
          onFocus={e => e.target.select()}
          onChange={e => set(e.target.value.toLowerCase().trim())}
        />
      </label>
    );
  }
  const rows = draft?.rows.flatMap((c, i) => {
    const flagged = draft.review.includes(i);
    if (reviewOnly ? !flagged : scope === 'line' && index !== i) return [];
    return [
      <div key={i} className={flagged ? 'st-review' : ''}>
        <small>
          {i + 1} · {time(c.start)} {flagged && t('studio.review')}
        </small>
        {!draft.replace && <small>{visible(cues[i].text)}</small>}
        <p>{visible(c.text)}</p>
      </div>,
    ];
  });
  return (
    <dialog
      className="st-ai"
      ref={dialog}
      aria-label={t('studio.assist')}
      onCancel={e => {
        e.preventDefault();
        stop();
        close();
      }}
    >
      <div className="st-head">
        <h2>{t('studio.assist')}</h2>
        <button
          aria-label={t('studio.close')}
          onClick={() => {
            stop();
            close();
          }}
        >
          <X />
        </button>
      </div>
      {!draft ? (
        <>
          <fieldset disabled={running}>
            <div className="st-row">
              <button className={!speech ? 'selected' : ''} onClick={() => switchMode(false)}>
                <Languages />
                {t('studio.translate')}
              </button>
              <button
                disabled={!project.video}
                className={speech ? 'selected' : ''}
                onClick={() => switchMode(true)}
              >
                <Mic />
                Whisper
              </button>
            </div>
            {!project.video && <small>{t('studio.needsAudio')}</small>}
            {isLoading ? (
              <p>{t('studio.loading')}</p>
            ) : isError || !model ? (
              <p role="alert">{t('studio.noModel')}</p>
            ) : (
              <>
                <div className="st-ai-fields">
                  <label>
                    {t('studio.model')}
                    <select value={model.id} onChange={e => setBackend(e.target.value)}>
                      {models.map(m => (
                        <option key={m.id} value={m.id}>
                          {m.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {t('studio.scope')}
                    <select value={scope} onChange={e => setScope(e.target.value)}>
                      <option value="line">
                        {t('studio.line')} {index + 1} · {time(cues[index].start)}
                      </option>
                      {speech && <option value="minute">{t('studio.minute')}</option>}
                      <option value="all">
                        {speech
                          ? t('studio.videoAll')
                          : t('studio.trackAll', { count: cues.length })}
                      </option>
                    </select>
                  </label>
                  {lang(
                    speech ? t('studio.spoken') : t('studio.from'),
                    language,
                    speech ? setSpoken : setSource
                  )}
                  {speech ? (
                    <label>
                      {t('studio.audio')}
                      <select value={track} onChange={e => setTrack(Number(e.target.value))}>
                        {(project.audio.length ? project.audio : ['1']).map((a, i) => (
                          <option key={i} value={i}>
                            {a}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : (
                    lang(t('studio.to'), target, setTarget)
                  )}
                </div>
                <datalist id="studio-languages">
                  {[
                    'de',
                    'en',
                    'ja',
                    'fr',
                    'it',
                    'es',
                    'zh',
                    'ko',
                    'ru',
                    'pt',
                    'ar',
                    'nl',
                    'pl',
                    'tr',
                  ].map(x => (
                    <option key={x} value={x}>
                      {new Intl.DisplayNames([document.documentElement.lang || 'en'], {
                        type: 'language',
                      }).of(x)}
                    </option>
                  ))}
                </datalist>
                {speech && model.id.startsWith('local:') && (
                  <label className="st-row">
                    <input type="checkbox" checked={vad} onChange={e => setVad(e.target.checked)} />
                    {t('studio.vad')}
                  </label>
                )}
                <small>{speech ? t('studio.speechInfo') : t('studio.translateInfo')}</small>
                {!model.local && <p role="alert">{t('studio.external')}</p>}
                {!valid && <p role="alert">{t('studio.languages')}</p>}
              </>
            )}
          </fieldset>
          {error && <p role="alert">{error}</p>}
          {running ? (
            <div className="st-row">
              <progress max="100" value={progress} />
              <span role="status">{progress}%</span>
              <button onClick={stop}>{t('studio.stop')}</button>
            </div>
          ) : (
            <button className="primary" disabled={!valid || !model} onClick={start}>
              {t('studio.generate')}
            </button>
          )}
        </>
      ) : (
        <>
          <div className="st-head">
            <h2>
              {model?.name} · {speech ? spoken : source + ' → ' + target}
            </h2>
            {!!draft.review.length && (
              <button aria-pressed={reviewOnly} onClick={() => setReviewOnly(!reviewOnly)}>
                {t('studio.flagged', { count: draft.review.length })}
              </button>
            )}
          </div>
          <div className="st-drafts">{rows}</div>
          <small>{draft.replace ? t('studio.replaceInfo') : t('studio.applyInfo')}</small>
          <div className="st-row">
            <button onClick={() => setDraft(undefined)}>{t('studio.backOptions')}</button>
            <button
              className="primary"
              disabled={!draft.rows.some((c, i) => c !== cues[i])}
              onClick={() => apply(draft)}
            >
              <Check />
              {draft.replace ? t('studio.replaceTrack') : t('studio.applyDraft')}
            </button>
          </div>
        </>
      )}
    </dialog>
  );
}
