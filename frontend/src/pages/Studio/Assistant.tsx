import { isTag, direction, spokenLanguage } from './language';
import { useStudioAudio } from './useStudioAudio';
import { loadJob } from './storage';
import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Languages, Mic, X, Check } from 'lucide-react';
import { api } from '@/api/core';
import { targetAddress, speechBusy, speechDraft, translateDraft, type Model, type Draft } from './drafts';
import { Proofread } from './Proofread';
import { editDialogue, visible, time, type Cue } from './document';
import type { Project } from './index';

type Props = {
  project: Project;
  initialSpeech: boolean;
  projectId: string;
  lang: string;
  glossary: string;
  index: number;
  cues: Cue[];
  audio: number;
  close: () => void;
  apply: (draft: Draft) => void;
};
export function Assistant({
  project,
  initialSpeech,
  projectId,
  lang: trackLang,
  glossary,
  index,
  cues,
  audio,
  close,
  apply,
}: Props) {
  const { t } = useTranslation('common');
  const dialog = useRef<HTMLDialogElement>(null);
  const controller = useRef<AbortController | null>(null);
  const [speech, setSpeech] = useState(initialSpeech && !!project.video);
  const [track, setTrack] = useState(audio);
  const [reuse, setReuse] = useState(true);
  const [newTrack, setNewTrack] = useState(true);
  const [vad, setVad] = useState(true);
  const [scope, setScope] = useState(speech ? 'minute' : 'line');
  const [backend, setBackend] = useState('');
  const [manualLanguage, setManualLanguage] = useState<string>();
  const [confirmedLanguage, confirmLanguage] = useState('');
  const [source, setSource] = useState(
    trackLang || (/[ぁ-んァ-ン]/.test(cues[index].text) ? 'ja' : 'en')
  );
  const [target, setTarget] = useState('de');
  const [corrections, correct] = useState<Record<number, string>>({});
  const [draft, setDraft] = useState<Draft>();
  const [error, setError] = useState('');
  const [progress, setProgress] = useState<number>();
  const [reviewOnly, setReviewOnly] = useState(false);
  const { data, isLoading, isError } = useQuery({
    queryKey: ['studio', 'models'],
    queryFn: async () =>
      (
        await api.get<{ speech: Model[]; translation: Model[]; whisper_enabled?: boolean }>(
          '/studio/models'
        )
      ).data,
    retry: false,
  });
  const models = (speech ? data?.speech : data?.translation) ?? [];
  const model = models.find(m => m.id === backend) ?? models[0];
  const [otherId, compare] = useState('');
  const [otherApproval, approveOther] = useState('');
  const [alternative, setAlternative] = useState<Draft>();
  const [choices, choose] = useState<Record<number, number>>({});
  const other =
    !speech && scope === 'line'
      ? models.find(m => m.id === otherId && m.id !== model?.id)
      : undefined;
  const otherAddress = other && JSON.stringify(targetAddress(other));
  const [termsFor, setTermsFor] = useState('');
  const [useTerms, setUseTerms] = useState(false);
  const terms = useQuery({
    queryKey: ['studio', 'terms', project.seriesId, target],
    enabled: !speech && !!project.seriesId && isTag(target) && termsFor === target,
    queryFn: async () =>
      (
        await api.get<{ terms: string[][] }>('/studio/glossary', {
          params: { target, series_id: project.seriesId },
        })
      ).data.terms,
  });
  const existing = new Set(
    glossary.split('\n').map(line => line.split('=')[0].trim().toLowerCase())
  );
  const additions = (!speech && termsFor === target ? (terms.data ?? []) : [])
    .filter(
      ([a, b]) =>
        !!a &&
        !!b &&
        !/[=\r\n]/.test(a + b) &&
        a.length <= 200 &&
        b.length <= 200 &&
        !existing.has(a.toLowerCase())
    )
    .slice(0, Math.max(0, 60 - existing.size))
    .map(([a, b]) => a + ' = ' + b);
  const effectiveGlossary = useTerms
    ? [glossary, ...additions].filter(Boolean).join('\n')
    : glossary;
  const [approval, approve] = useState('');
  const address = model && JSON.stringify(targetAddress(model));
  const { info, tags, audioLabels } = useStudioAudio(project, speech);
  const tagged = spokenLanguage(tags?.[track] ?? project.audioLanguages?.[track]);
  const spoken = spokenLanguage(manualLanguage ?? tagged);
  const mismatch = !!tagged && !!spoken && tagged !== spoken;
  const consentKey = [track, tagged, spoken].join('/');
  const language = speech ? spoken : source;
  const validLanguages =
    !(scope === 'line' && cues[index].locked) &&
    (speech ? !!spoken && (!mismatch || confirmedLanguage === consentKey) : isTag(language)) &&
    (speech || (isTag(target) && source.toLowerCase() !== target.toLowerCase()));
  const valid =
    (!other || other.local || otherApproval === otherAddress) &&
    validLanguages &&
    !!model &&
    !model.blocked &&
    (model.local || approval === address);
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
    compare('');
    approveOther('');
    setBackend('');
    approve('');
    setError('');
    setScope(value ? 'minute' : 'line');
  }
  async function start() {
    if (!model || !valid) return;
    const job = new AbortController();
    controller.current = job;
    setProgress(0);
    setError('');
    setAlternative(undefined);
    choose({});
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
      const whole = scope === 'all';
      const version =
        speech && whole ? (await info.refetch({ throwOnError: true })).data?.version : undefined;
      const key = JSON.stringify([
        model.id,
        model.name,
        model.host,
        model.destination,
        model.limit,
        speech,
        source,
        language,
        target,
        track,
        vad,
        effectiveGlossary,
        project.video,
        version,
        cues,
      ]);
      const old = whole && reuse ? await loadJob(projectId) : undefined;
      const config = {
        ...params,
        glossary: effectiveGlossary,
        projectId,
        cache: whole ? (old?.key === key ? old : { key, parts: {} }) : undefined,
      };
      job.signal.throwIfAborted();
      const result = speech
        ? await speechDraft(config, project.video!, track, vad, scope === 'minute')
        : await translateDraft(config, target);
      if (other && !job.signal.aborted) {
        try {
          const second = await translateDraft(
            { ...params, model: other, glossary: effectiveGlossary },
            target
          );
          if (!job.signal.aborted) setAlternative(second);
        } catch {
          if (!job.signal.aborted) setError(t('studio.modelError'));
        }
      }
      if (!job.signal.aborted) correct({});
      setDraft({
        ...result,
        review:
          !speech && scope === 'line' && newTrack
            ? [...result.review, ...cues.flatMap((_, i) => (i === index ? [] : [i]))]
            : result.review,
        newLang:
          result.replace || (!speech && (newTrack || whole))
            ? speech
              ? spoken
              : target
            : undefined,
        model: model.name,
      });
    } catch (e) {
      if (!job.signal.aborted)
        setError(
          speech && speechBusy(e)
            ? t('studio.speechBusy')
            : e instanceof Error && e.message === 'silent'
              ? t('studio.silent')
              : t('studio.modelError')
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
          maxLength={speech ? 3 : 63}
          value={value}
          onFocus={e => e.target.select()}
          onChange={e => {
            setUseTerms(false);
            set(e.target.value.toLowerCase().trim());
          }}
        />
      </label>
    );
  }
  const reviewers = models.filter(m => m.reviewer);
  const rows = draft?.rows.flatMap((c, i) => {
    const flagged = draft.review.includes(i);
    if (reviewOnly ? !flagged : scope === 'line' && index !== i) return [];
    return [
      <div key={i} className={flagged ? 'st-review' : ''}>
        <small>
          {i + 1} · {time(c.start)} {flagged && t('studio.review')}
        </small>
        {!draft.replace && <small dir={direction(source)}>{visible(cues[i].text)}</small>}
        {alternative && <strong>{model?.name}</strong>}
        <p dir={direction(speech ? spoken : target)}>{visible(c.text)}</p>
        {alternative && (
          <>
            <button
              aria-pressed={!choices[i]}
              onClick={() => {
                correct({});
                choose({ [i]: 0 });
              }}
            >
              {t('studio.useVersion')}
            </button>
            <strong>
              {other?.name} {alternative.review.includes(i) && t('studio.review')}
            </strong>
            <p dir={direction(target)}>{visible(alternative.rows[i].text)}</p>
            <button
              aria-pressed={choices[i] === 1}
              onClick={() => {
                correct({});
                choose({ [i]: 1 });
              }}
            >
              {t('studio.useVersion')}
            </button>
          </>
        )}
        {!speech &&
          reviewers.length > 0 &&
          !cues[i].locked &&
          !cues[i].accepted &&
          choices[i] !== 2 &&
          (corrections[i] ? (
            <div>
              <p dir="auto">{corrections[i]}</p>
              <button
                onClick={() =>
                  correct(old => {
                    const next = { ...old };
                    delete next[i];
                    return next;
                  })
                }
              >
                {t('studio.undoCorrection')}
              </button>
            </div>
          ) : (
            <Proofread
              key={choices[i] ?? 0}
              models={reviewers}
              source={source}
              target={target}
              cues={cues}
              i={i}
              draft={visible((choices[i] === 1 && alternative ? alternative.rows[i] : c).text)}
              use={text => correct(old => ({ ...old, [i]: text }))}
            />
          ))}
        {!speech && scope === 'all' && !cues[i].locked && (
          <button
            aria-pressed={choices[i] === 2}
            onClick={() => choose(prev => ({ ...prev, [i]: prev[i] === 2 ? 0 : 2 }))}
          >
            {t('studio.originalLine')}
          </button>
        )}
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
      <p className="st-scope">
        {project.name} · {trackLang} · {t('studio.line')} {index + 1}
      </p>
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
              <p role="alert">
                {speech && data?.whisper_enabled === false
                  ? t('studio.speechDisabled')
                  : t('studio.noModel')}
              </p>
            ) : (
              <>
                <div className="st-ai-fields">
                  <label>
                    {t('studio.model')}
                    <select
                      value={model.id}
                      onChange={e => {
                        approve('');
                        compare('');
                        approveOther('');
                        setBackend(e.target.value);
                      }}
                    >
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
                    speech ? (manualLanguage ?? tagged) : language,
                    speech
                      ? value => {
                          setManualLanguage(value);
                          confirmLanguage('');
                        }
                      : setSource
                  )}
                  {speech ? (
                    <label>
                      {t('studio.audio')}
                      <select
                        value={track}
                        onChange={e => {
                          setTrack(Number(e.target.value));
                          setManualLanguage(undefined);
                          confirmLanguage('');
                        }}
                      >
                        {(audioLabels.length ? audioLabels : ['1']).map((a, i) => (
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

                {speech && !tagged && <small>{t('studio.audioLanguageUnknown')}</small>}
                {speech && mismatch && (
                  <label className="st-row">
                    <input
                      type="checkbox"
                      checked={confirmedLanguage === consentKey}
                      onChange={e => confirmLanguage(e.target.checked ? consentKey : '')}
                    />
                    {t('studio.confirmAudioLanguage', { tag: tagged, chosen: spoken })}
                  </label>
                )}
                {speech && scope === 'line' && <small>{t('studio.speechLineContext')}</small>}
                {speech && model.id.startsWith('local:') && (
                  <label className="st-row">
                    <input type="checkbox" checked={vad} onChange={e => setVad(e.target.checked)} />
                    {t('studio.vad')}
                  </label>
                )}
                {!speech && scope === 'line' && (
                  <label className="st-row">
                    <input
                      type="checkbox"
                      checked={newTrack}
                      onChange={e => setNewTrack(e.target.checked)}
                    />
                    {t('studio.newTarget')}
                  </label>
                )}
                {scope === 'all' && (
                  <>
                    <label className="st-row">
                      <input
                        type="checkbox"
                        checked={reuse}
                        onChange={e => setReuse(e.target.checked)}
                      />
                      {t('studio.resume')}
                    </label>
                    <small>
                      {speech && info.data?.duration && model.id.startsWith('local:')
                        ? t('studio.estimate', {
                            minutes: Math.ceil(
                              ((info.data.duration / 60000) *
                                (model.id === 'local:tiny' ? 4.5 : vad ? 9 : 16)) /
                                60
                            ),
                          })
                        : t('studio.expensive')}
                    </small>
                  </>
                )}
                <details>
                  <summary>{t('studio.roleDetails')}</summary>
                  <small>{speech ? t('studio.speechInfo') : t('studio.translateInfo')}</small>
                </details>
                <small>
                  {t(`studio.${model.destination ?? (model.local ? 'localHost' : 'unknownHost')}`)}
                  {model.host && ' · ' + model.host}
                </small>
                {model.blocked && <p role="alert">{t('studio.smallMemory')}</p>}
                {!model.local && (
                  <>
                    <p role="alert">
                      {t('studio.external')}{' '}
                      {speech ? t('studio.speechInfo') : t('studio.translateInfo')}
                    </p>
                    <label>
                      <input
                        type="checkbox"
                        checked={approval === address}
                        onChange={e => approve(e.target.checked ? (address ?? '') : '')}
                      />
                      {t('studio.approveTarget')}
                    </label>
                  </>
                )}
                {!validLanguages && !(speech && (mismatch || (!tagged && !manualLanguage))) && (
                  <p role="alert">{t('studio.languages')}</p>
                )}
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
            <>
              {!speech && model && (
                <>
                  {project.seriesId && isTag(target) && (
                    <details>
                      <summary>{t('studio.useSeries')}</summary>
                      <button
                        type="button"
                        onClick={() => {
                          setTermsFor(target);
                          setUseTerms(false);
                        }}
                      >
                        {t('studio.useSeries')}
                      </button>
                      {termsFor === target &&
                        (terms.isError ? (
                          <small>{t('studio.termFail')}</small>
                        ) : (
                          terms.data &&
                          (additions.length ? (
                            <>
                              <ul>
                                {additions.map(line => (
                                  <li dir="auto" key={line}>
                                    {line}
                                  </li>
                                ))}
                              </ul>
                            </>
                          ) : (
                            <small>{t('studio.noTerms')}</small>
                          ))
                        ))}
                    </details>
                  )}
                  {!!additions.length && (
                    <label>
                      <input
                        type="checkbox"
                        checked={useTerms}
                        onChange={e => setUseTerms(e.target.checked)}
                      />
                      {t('studio.seriesTerms', { count: additions.length })}
                    </label>
                  )}
                  {scope === 'line' && models.length > 1 && (
                    <>
                      <label>
                        {t('studio.compareTranslation')}
                        <select
                          value={other?.id ?? ''}
                          onChange={event => {
                            compare(event.target.value);
                            approveOther('');
                          }}
                        >
                          <option value="">{t('studio.compareOff')}</option>
                          {models
                            .filter(m => m.id !== model.id)
                            .map(m => (
                              <option key={m.id} value={m.id}>
                                {m.name}
                              </option>
                            ))}
                        </select>
                      </label>
                      {other && !other.local && (
                        <label>
                          {other.host || other.name} · {t('studio.external')}
                          <input
                            type="checkbox"
                            checked={otherApproval === otherAddress}
                            onChange={e =>
                              approveOther(e.target.checked ? (otherAddress ?? '') : '')
                            }
                          />
                          {t('studio.approveTarget')}
                        </label>
                      )}
                    </>
                  )}
                  <small>
                    {t('studio.requestCount', {
                      count:
                        scope === 'line'
                          ? other
                            ? 2
                            : 1
                          : Math.ceil(cues.length / (model.limit || 1)),
                    })}
                  </small>
                  {(!model.local || (other && !other.local)) && (
                    <small>{t('studio.unknownPrice')}</small>
                  )}
                </>
              )}
              <button className="primary" disabled={!valid || !model} onClick={start}>
                {t('studio.generate')}
              </button>
            </>
          )}
        </>
      ) : (
        <>
          <div className="st-head">
            {error && <p role="alert">{error}</p>}
            <h2>
              {model?.name} · {speech ? spoken : source + ' → ' + target}
            </h2>
            {!!draft.review.length && (
              <button aria-pressed={reviewOnly} onClick={() => setReviewOnly(!reviewOnly)}>
                {t('studio.flagged', { count: draft.review.length })}
              </button>
            )}
          </div>
          {speech && scope === 'line' && draft.review.includes(index) && (
            <p role="status">{t('studio.speechUncertain')}</p>
          )}
          <div className="st-drafts">{rows}</div>
          <small>{draft.newLang ? t('studio.keepSource') : t('studio.applyInfo')}</small>
          <div className="st-row">
            <button onClick={() => setDraft(undefined)}>{t('studio.backOptions')}</button>
            <button
              className="primary"
              disabled={
                !(choices[index] === 1 && alternative ? alternative : draft).rows.some(
                  (c, i) => choices[i] !== 2 && (c !== cues[i] || !!corrections[i])
                )
              }
              onClick={() => {
                const second = alternative && choices[index] === 1 ? alternative : undefined;
                const kept = Object.keys(choices)
                  .map(Number)
                  .filter(i => choices[i] === 2);
                apply({
                  ...draft,
                  model: second ? other?.name : draft.model,
                  rows: (second ?? draft).rows.map((row, i) =>
                    kept.includes(i)
                      ? cues[i]
                      : corrections[i]
                        ? { ...row, text: editDialogue(row.text, corrections[i]) }
                        : row
                  ),
                  review: [
                    ...new Set([
                      ...draft.review.filter(i => !second || i !== index),
                      ...(second?.review ?? []),
                      ...kept,
                    ]),
                  ],
                });
              }}
            >
              <Check />
              {draft.newLang ? t('studio.addTarget') : t('studio.applyDraft')}
            </button>
          </div>
        </>
      )}
    </dialog>
  );
}
