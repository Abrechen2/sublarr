import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Play, ScanSearch, X } from 'lucide-react';
import { api } from '@/api/core';
import { spoken } from './analysis';
import { invalid, time, visible, type Cue } from './document';
import { speechBusy, type Model } from './drafts';
import { direction, spokenLanguage } from './language';
import { PositionLayer } from './PositionLayer';
import { geometry } from './placement';
import { usePlayback } from './usePlayback';
import type { Track } from './workspace';

type Report = {
  source: 'embedded' | 'audio';
  kind:
    | 'aligned'
    | 'offset'
    | 'drift'
    | 'cut'
    | 'ambiguous_cut'
    | 'conflict'
    | 'uncertain'
    | 'bounds'
    | 'limit';
  rows: [number, number][];
  match?: number;
  samples?: { index: number }[];
  cuts?: number[];
  hint_ms?: number | null;
};
type Props = {
  video: string;
  track: Track;
  audio: number;
  label?: string;
  language?: string;
  edit: (rows: Cue[]) => void;
  move: (index: number) => void;
  pause: () => void;
  manual?: (shift: number) => void;
};
const delta = (n: number) => (n > 0 ? '+' : '') + n + ' ms';

function Checkpoint({
  track,
  video,
  audio,
  rows,
  index,
  close,
}: Pick<Props, 'track' | 'video' | 'audio'> & {
  rows: Cue[];
  index: number;
  close: () => void;
}) {
  const { t } = useTranslation('common');
  const dialog = useRef<HTMLDialogElement>(null);
  const [after, toggle] = useState(true);
  const cues = after ? rows : track.doc.cues;
  const cue = cues[index];
  const player = usePlayback(
    { name: '', video, doc: track.doc, audio: [] },
    cue,
    audio,
    Math.max(0, cue.start - 1000)
  );
  const dir = direction(track.lang, track.direction);
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);
  function play(next: boolean) {
    toggle(next);
    const start = (next ? rows : track.doc.cues)[index].start;
    void player.seek(Math.max(0, start - 1000), true);
  }
  return (
    <dialog
      className="st-timing-player"
      ref={dialog}
      onCancel={close}
      aria-label={t('studio.timingPreview')}
      onKeyDown={e => e.stopPropagation()}
    >
      <div className="st-head">
        <strong>
          {t('studio.line')} #{index + 1} · {time(cue.start)}
        </strong>
        <button onClick={close} aria-label={t('studio.close')}>
          <X />
        </button>
      </div>
      <div className="st-stage">
        <div className="st-screen" style={{ aspectRatio: player.aspect }}>
          {player.screen}
          {track.format === 'srt' && (
            <div dir={dir} className="st-sub">
              {cues
                .filter(c => c.start <= player.now && c.end > player.now)
                .map(c => visible(c.text))
                .join('\n')}
            </div>
          )}
        </div>
        {track.format === 'ass' && (
          <PositionLayer
            dir={dir}
            cues={cues}
            geometry={geometry(track.doc.ass)}
            index={index}
            ms={player.now}
            editing={false}
            change={() => {}}
          />
        )}
        {player.controls}
      </div>
      <div className="st-row">
        {[false, true].map(n => (
          <button
            key={String(n)}
            aria-pressed={after === n}
            className={after === n ? 'selected' : ''}
            disabled={player.busy}
            onClick={() => play(n)}
          >
            <Play />
            {t(n ? 'studio.timingAfter' : 'studio.timingBefore')} ·{' '}
            {time((n ? rows : track.doc.cues)[index].start)}
          </button>
        ))}
      </div>
    </dialog>
  );
}

function WordCheck({
  video,
  audio,
  language,
  rows,
  points,
}: Pick<Props, 'video' | 'audio' | 'language'> & { rows: Cue[]; points: { index: number }[] }) {
  const { t } = useTranslation('common');
  const [open, expand] = useState(false);
  const { data, isLoading, isError } = useQuery({
    queryKey: ['studio', 'models'],
    enabled: open,
    retry: false,
    queryFn: async () => (await api.get<{ speech: Model[] }>('/studio/models')).data,
  });
  const choices = data?.speech.filter(m => m.local && m.word_timestamps && !m.blocked) ?? [];
  const [id, choose] = useState('');
  const [tag, set] = useState(spokenLanguage(language));
  const [confirmed, confirm] = useState(false);
  const tagged = spokenLanguage(language);
  const chosen = spokenLanguage(tag);
  const mismatch = !!tagged && !!chosen && tagged !== chosen;
  const model = choices.find(m => m.id === id) ?? choices[0];
  const [checks, show] = useState<Record<number, number | null>>({});
  const [busy, run] = useState(false);
  const [failed, fail] = useState<string>();
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function check() {
    const job = new AbortController();
    controller.current = job;
    run(true);
    fail(undefined);
    show({});
    try {
      for (const { index } of points) {
        const c = rows[index];
        const { data } = await api.post<{ speech_ms: number | null }>(
          '/studio/timing',
          {
            path: video,
            audio,
            start_ms: 0,
            sample: [c.start, c.end],
            model: model.id,
            language: spokenLanguage(tag),
          },
          { signal: job.signal, timeout: 120000 }
        );
        if (job.signal.aborted) return;
        show(old => ({ ...old, [index]: data.speech_ms }));
      }
    } catch (error) {
      if (!job.signal.aborted) fail(speechBusy(error) ? 'studio.speechBusy' : 'studio.modelError');
    } finally {
      run(false);
    }
  }
  return (
    <details onToggle={e => expand(e.currentTarget.open)}>
      <summary>{t('studio.timingWhisper')}</summary>
      {isLoading ? (
        t('studio.loading')
      ) : isError ? (
        <p role="alert">{t('studio.modelError')}</p>
      ) : !model ? (
        <p>{t('studio.timingNoLocal')}</p>
      ) : (
        <>
          <p>{t('studio.timingLocalInfo', { count: points.length })}</p>
          <div className="st-row">
            <select
              aria-label={t('studio.model')}
              disabled={busy}
              value={model.id}
              onChange={e => {
                choose(e.target.value);
                show({});
              }}
            >
              {choices.map(m => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
            <label>
              {t('studio.spoken')}{' '}
              <input
                size={4}
                disabled={busy}
                maxLength={3}
                value={tag}
                placeholder="de"
                onChange={e => {
                  confirm(false);
                  set(e.target.value);
                  show({});
                }}
              />
            </label>
            {busy ? (
              <button onClick={() => controller.current?.abort()}>
                {t('studio.timingCancel')}
              </button>
            ) : (
              <button disabled={!chosen || (mismatch && !confirmed)} onClick={check}>
                {t('studio.timingWordCheck')}
              </button>
            )}
          </div>
          {mismatch && (
            <label className="st-row">
              <input
                type="checkbox"
                checked={confirmed}
                disabled={busy}
                onChange={e => confirm(e.target.checked)}
              />
              {t('studio.confirmAudioLanguage', { tag: tagged, chosen })}
            </label>
          )}
          <div className="st-row" role="status">
            {Object.entries(checks).map(([k, ms]) => (
              <span key={k}>
                #{Number(k) + 1} ·{' '}
                {ms === null ? t('studio.timingUnclear') : delta(ms - rows[Number(k)].start)}
              </span>
            ))}
            {busy && t('studio.audioBusy')}
          </div>
          {failed && <p role="alert">{t(failed)}</p>}
        </>
      )}
    </details>
  );
}

export function TimingAssistant({
  video,
  audio,
  label,
  language,
  track,
  edit,
  move,
  pause,
  manual,
}: Props) {
  const { t } = useTranslation('common');
  const cues = track.doc.cues;
  const [request, setRequest] = useState<{ cues: Cue[]; data: Report }>();
  const [busy, run] = useState(false);
  const [failed, fail] = useState<string>();
  const [selected, select] = useState<number>();
  const controller = useRef<AbortController | null>(null);
  const current = request?.cues === cues ? request.data : undefined;
  // studio_sync validates every pair, including signs and locked rows.
  // Keep the original indices so neither analysis nor navigation shifts lines.
  const { indices, duration, range } = useMemo(() => {
    const indices: number[] = [];
    const duration: number[] = [];
    const range: number[] = [];
    cues.forEach((c, i) => {
      if (spoken(c)) indices.push(i);
      if (
        !Number.isInteger(c.start) ||
        !Number.isInteger(c.end) ||
        c.start < 0 ||
        c.end > 86_400_000
      )
        range.push(i);
      else if (c.end <= c.start) duration.push(i);
    });
    return { indices, duration, range };
  }, [cues]);
  const dialogue = ['dialog', 'sdh'].includes(track.role) && indices.length >= 5;
  const tooMany = cues.length > 10_000;
  const canCheck = dialogue && !tooMany && !duration.length && !range.length;
  useEffect(() => () => controller.current?.abort(), [cues]);
  async function check(mode: 'auto' | 'audio') {
    if (!canCheck) return;
    const job = new AbortController();
    controller.current = job;
    run(true);
    fail(undefined);
    setRequest(undefined);
    showMore(40);
    select(undefined);
    try {
      const { data } = await api.post<Report>(
        '/studio/timing',
        {
          path: video,
          audio,
          start_ms: 0,
          mode,
          rows: cues.map(c => [c.start, c.end]),
          dialogue: indices,
        },
        { signal: job.signal, timeout: 180000 }
      );
      if (!job.signal.aborted) setRequest({ cues, data });
    } catch (error) {
      if (!job.signal.aborted) fail(speechBusy(error) ? 'studio.speechBusy' : 'studio.audioFailed');
    } finally {
      run(false);
    }
  }
  const plan = useMemo(() => {
    if (!current?.rows.length || current.rows.length !== cues.length) return;
    const rows = cues.map((c, i) => {
      const [start, end] = current.rows[i];
      if (c.locked || (start === c.start && end === c.end)) return c;
      return { ...c, start, end, accepted: false };
    });
    if (rows.some(invalid)) return;
    const changed = rows.flatMap((c, i) => (c !== cues[i] ? [i] : []));
    return { rows, changed };
  }, [cues, current]);
  const points =
    current?.samples ??
    [...new Set([indices[0], indices[Math.floor(indices.length / 2)], indices.at(-1)!])].map(
      index => ({ index })
    );
  const conflict = useMemo(() => {
    if (!plan || !cues.some(c => c.locked)) return false;
    // A locked cue keeps its original time. Revalidate each cut after that
    // substitution, including non-dialogue layers such as fixed signs.
    for (const cut of current?.cuts ?? []) {
      let leftEnd = -Infinity;
      let rightStart = Infinity;
      cues.forEach((cue, i) => {
        if (cue.start < cut) leftEnd = Math.max(leftEnd, plan.rows[i].end);
        else rightStart = Math.min(rightStart, plan.rows[i].start);
      });
      if (leftEnd > rightStart) return true;
    }
    const order = [...indices].sort((a, b) => cues[a].start - cues[b].start);
    return order.some((i, pos) => {
      if (!pos) return false;
      const prev = order[pos - 1];
      if (Boolean(cues[i].locked) === Boolean(cues[prev].locked)) return false;
      const a = plan.rows[prev],
        b = plan.rows[i];
      return (
        b.start < a.start ||
        Math.min(0, b.start - a.end) < Math.min(0, cues[i].start - cues[prev].end)
      );
    });
  }, [plan, cues, indices, current]);
  const [shown, showMore] = useState(40);
  function timingIssue(message: string, lines: number[]) {
    if (!lines.length) return null;
    return (
      <div className="st-alert" role="alert">
        {message}
        <div className="st-row st-scroll">
          {lines.slice(0, shown).map(i => (
            <button type="button" key={i} onClick={() => move(i)}>
              {t('studio.line')} #{i + 1}
            </button>
          ))}
          {lines.length > shown && (
            <button type="button" onClick={() => showMore(n => n + 100)}>
              {t('studio.moreAnalysis')}
            </button>
          )}
        </div>
      </div>
    );
  }
  return (
    <section className="st-timing">
      <div className="st-row">
        {busy ? (
          <button onClick={() => controller.current?.abort()}>{t('studio.timingCancel')}</button>
        ) : (
          <button className="primary" disabled={!canCheck} onClick={() => check('auto')}>
            <ScanSearch />
            {t('studio.timingCheck')}
          </button>
        )}
        <button disabled={!canCheck || busy} onClick={() => check('audio')}>
          {t('studio.audioMatch')} · {label || '#' + (audio + 1)}
        </button>
        {!dialogue && <small>{t('studio.timingDialogue')}</small>}
        {busy && <span role="status">{t('studio.audioBusy')}</span>}
      </div>
      {tooMany && <p role="alert">{t('studio.timingTooMany')}</p>}
      {timingIssue(t('studio.timingDuration'), duration)}
      {timingIssue(t('studio.timingRange'), range)}
      {canCheck && failed && <p role="alert">{t(failed)}</p>}
      {current && (
        <div className="st-timing-verdict" role="status">
          <strong>{t(`studio.timing_${current.kind}`)}</strong>
          <small>
            {t(current.source === 'embedded' ? 'studio.timingEmbedded' : 'studio.audio')}
            {current.match !== undefined &&
              ' · ' + t('studio.timingMatch', { percent: current.match })}
          </small>
          {current.cuts?.map(c => (
            <span key={c}>{t('studio.timingAt', { at: time(c) })}</span>
          ))}
          {current.kind === 'ambiguous_cut' && (
            <div className="st-row">
              {current.samples?.map(({ index }) => (
                <button key={index} type="button" onClick={() => move(index)}>
                  {t('studio.line')} #{index + 1}
                </button>
              ))}
            </div>
          )}
          {current.hint_ms != null && manual && (
            <button onClick={() => manual(current.hint_ms!)}>
              {t('studio.timingManual', { offset: delta(current.hint_ms) })}
            </button>
          )}
        </div>
      )}
      {current && !plan && canCheck && (
        <WordCheck video={video} audio={audio} language={language} rows={cues} points={points} />
      )}
      {current && plan && (
        <>
          <div className="st-timing-points">
            {points.map(({ index }, i) => (
              <button
                key={index}
                onClick={() => {
                  pause();
                  select(index);
                }}
              >
                <span>
                  <Play />
                  {t(
                    i === 0
                      ? 'studio.timingStart'
                      : i === points.length - 1
                        ? 'studio.timingEnd'
                        : 'studio.timingScene'
                  )}{' '}
                  · #{index + 1}
                </span>
                <span>
                  {time(cues[index].start)} → {time(plan.rows[index].start)}
                </span>
                <strong>
                  {plan.rows[index].start === cues[index].start
                    ? t('studio.timingSame')
                    : t(
                        plan.rows[index].start < cues[index].start
                          ? 'studio.timingEarlier'
                          : 'studio.timingLater',
                        { offset: Math.abs(plan.rows[index].start - cues[index].start) }
                      )}
                </strong>
              </button>
            ))}
          </div>
          <WordCheck
            video={video}
            audio={audio}
            language={language}
            rows={plan.rows}
            points={points}
          />
          {conflict && <p role="alert">{t('studio.timingLocked')}</p>}
          {!conflict && current.kind !== 'aligned' && plan.changed.length > 0 && (
            <>
              <details>
                <summary>{t('studio.timingDiff', { count: plan.changed.length })}</summary>
                <div className="st-scroll">
                  {plan.changed.slice(0, shown).map(i => (
                    <div key={i}>
                      #{i + 1} · {time(cues[i].start)} → {time(plan.rows[i].start)} ·{' '}
                      <bdi>{visible(cues[i].text)}</bdi>
                    </div>
                  ))}
                  {plan.changed.length > shown && (
                    <button onClick={() => showMore(n => n + 100)}>
                      {t('studio.moreAnalysis')}
                    </button>
                  )}
                </div>
              </details>
              <div className="st-row">
                <button
                  className="primary"
                  onClick={() => {
                    edit(plan.rows);
                    setRequest(undefined);
                  }}
                >
                  {t('studio.timingApply')}
                </button>
                <small>{t('studio.timingDraft')}</small>
              </div>
            </>
          )}
          {selected !== undefined && (
            <Checkpoint
              track={track}
              video={video}
              audio={audio}
              rows={plan.rows}
              index={selected}
              close={() => select(undefined)}
            />
          )}
        </>
      )}
    </section>
  );
}
