import { useMemo, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Move,
  ArrowLeft,
  Download,
  FilePlus2,
  Play,
  Trash2,
  Undo2,
  Subtitles,
  AudioLines,
  ChevronLeft,
  ChevronRight,
  Clapperboard,
  Repeat,
} from 'lucide-react';
import { api } from '@/api/core';
import type { Project } from './index';
import { invalid, serialize, time, visible, type Cue } from './document';

import { PositionLayer } from './PositionLayer';
import { geometry } from './placement';

function waveform(blob: Blob, canvas: HTMLCanvasElement) {
  const context = new AudioContext();
  return blob
    .arrayBuffer()
    .then(data => context.decodeAudioData(data))
    .then(buffer => {
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = '#22bbd4';
      const samples = buffer.getChannelData(0);
      for (let i = 0; i < canvas.width; i += 3) {
        let peak = 0;
        for (
          let j = Math.floor((i * samples.length) / canvas.width);
          j < Math.min(samples.length, ((i + 3) * samples.length) / canvas.width);
          j++
        )
          peak = Math.max(peak, Math.abs(samples[j]));
        const h = Math.min(32, Math.max(1, Math.sqrt(peak) * 40));
        ctx.fillRect(i, 32 - h, 2, h * 2);
      }
    })
    .finally(() => context.close());
}
export default function Editor({ project, close }: { project: Project; close: () => void }) {
  const { t } = useTranslation('common');
  const [cues, setCues] = useState(project.doc.cues);
  const [index, setIndex] = useState(0);
  const [history, setHistory] = useState<{ cues: Cue[]; index: number }[]>([]);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [format, setFormat] = useState<'ass' | 'srt'>(project.doc.ass ? 'ass' : 'srt');
  const [audio, setAudio] = useState(0);
  const [playing, setPlaying] = useState<{
    url: string;
    blob: Blob;
    offset: number;
    duration: number;
  }>();
  const [now, setNow] = useState(0);
  const [busy, setBusy] = useState(false);
  const [loop, setLoop] = useState(false);
  const [wave, setWave] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState(false);
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const request = useRef<AbortController | null>(null);
  const cue = cues[index];
  const layout = useMemo(() => geometry(project.doc.ass), [project.doc.ass]);
  const [aspect, setAspect] = useState<number>();
  const [showTags, setShowTags] = useState(false);
  const [positionMode, setPositionMode] = useState(true);
  // Preserve leading ASS overrides when replacing the whole dialogue in text mode.
  const protectedPrefix =
    (format === 'ass' || project.doc.ass || cue.positioned) && !showTags
      ? (cue.text.match(/^(?:\{[^{}]*\})+/)?.[0] ?? '')
      : '';
  const positioning = format === 'ass' && (!playing || positionMode);
  function startPositioning() {
    const v = video.current;
    if (v && playing) {
      v.pause();
      const instant = playing.offset + Math.round(v.currentTime * 1000);
      if (instant < cue.start || instant >= cue.end) {
        v.currentTime = Math.max(0, (cue.start - playing.offset) / 1000);
        setNow(cue.start);
      } else setNow(instant);
    }
    setPositionMode(true);
  }
  const [page, setPage] = useState(0);
  const filtered = cues
    .map((c, i) => ({ c, i }))
    .filter(({ c }) => c.text.toLowerCase().includes(query.toLowerCase()));
  const pages = Math.max(1, Math.ceil(filtered.length / 50));
  const current = Math.min(page, pages - 1);
  useEffect(
    () => () => {
      request.current?.abort();
    },
    []
  );
  const clipUrl = playing?.url;
  useEffect(
    () => () => {
      if (clipUrl) URL.revokeObjectURL(clipUrl);
    },
    [clipUrl]
  );
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true;
    };
    function guardNavigation(event: MouseEvent) {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey) return;
      const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
      if (link && !link.hasAttribute('download') && !confirm(t('studio.discard'))) {
        event.preventDefault();
        event.stopPropagation();
      }
    }
    document.addEventListener('click', guardNavigation, true);
    window.addEventListener('beforeunload', warn);
    return () => {
      document.removeEventListener('click', guardNavigation, true);
      window.removeEventListener('beforeunload', warn);
    };
  }, [dirty, t]);
  function edit(next: Cue[], target = index) {
    setHistory(h => [...h.slice(-39), { cues, index }]);
    setDirty(true);
    setSaved(false);
    setCues(next);
    setIndex(target);
    setError('');
  }
  function patch(changes: Partial<Cue>) {
    edit(cues.map((c, i) => (i === index ? { ...c, ...changes } : c)));
  }
  function move(i: number) {
    setIndex(i);
    setError('');
    setQuery('');
    setPage(Math.floor(i / 50));
    if (playing && video.current) {
      const relative = cues[i].start - playing.offset;
      video.current.pause();
      if (relative >= 0 && relative < playing.duration) {
        video.current.currentTime = relative / 1000;
        setNow(cues[i].start);
      } else setPlaying(undefined);
    }
  }
  async function load() {
    const controller = new AbortController();
    request.current?.abort();
    request.current = controller;
    const offset = Math.max(0, cue.start - 1000);
    setBusy(true);
    setPlaying(undefined);
    setError('');
    setWave(false);
    try {
      const { data } = await api.post<Blob>(
        '/studio/preview',
        { path: project.video, start_ms: offset, audio },
        { responseType: 'blob', timeout: 55000, signal: controller.signal }
      );
      if (controller.signal.aborted) return;
      setPositionMode(true);
      setNow(offset);
      setPlaying({ url: URL.createObjectURL(data), blob: data, offset, duration: 10000 });
    } catch {
      if (!controller.signal.aborted) setError(t('studio.previewError'));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  function download() {
    try {
      const content = serialize({ ...project.doc, cues }, format);
      if (
        (Boolean(project.doc.ass) !== (format === 'ass') ||
          (format === 'srt' && cues.some(c => c.positioned))) &&
        !window.confirm(t('studio.loss'))
      )
        return;
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
      link.download = project.name.replace(/\.(ass|srt)$/i, '') + '.studio.' + format;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      setSaved(true);
      setDirty(false);
      setError('');
    } catch {
      const pos = cues.findIndex(invalid);
      if (pos !== -1) move(pos);
      setError(t('studio.invalid'));
    }
  }
  const active = playing
    ? cues
        .filter(c => c.start <= now && c.end > now)
        .map(c => visible(c.text))
        .join('\n')
    : visible(cue.text);
  return (
    <div className="studio editing">
      <aside>
        <h2>
          <Clapperboard />
          {t('studio.title')}
        </h2>
        <button
          onClick={() => {
            if (!dirty || confirm(t('studio.discard'))) close();
          }}
        >
          <ArrowLeft />
          {t('studio.library')}
        </button>
        <button
          className="primary"
          onClick={() => {
            const start = cue.end;
            edit(
              [
                ...cues.slice(0, index + 1),
                { start, end: start + 2500, text: '' },
                ...cues.slice(index + 1),
              ],
              index + 1
            );
            setPage(Math.floor((index + 1) / 50));
            setQuery('');
            setPlaying(undefined);
          }}
        >
          <FilePlus2 />
          {t('studio.add')}
        </button>
        <button
          disabled={!history.length}
          onClick={() => {
            const old = history.at(-1)!;
            setCues(old.cues);
            setIndex(old.index);
            setHistory(history.slice(0, -1));
            setPage(Math.floor(old.index / 50));
            setQuery('');
            setDirty(true);
            setSaved(false);
            if (old.index !== index) setPlaying(undefined);
          }}
        >
          <Undo2 />
          {t('studio.undo')}
        </button>
        <button
          disabled={cues.length === 1}
          onClick={() => {
            edit(
              cues.filter((_, i) => i !== index),
              Math.min(index, cues.length - 2)
            );
            setPlaying(undefined);
          }}
        >
          <Trash2 />
          {t('studio.remove')}
        </button>
      </aside>
      <section>
        <div className="st-head">
          <div>
            <small>
              {t('studio.title')} · {cues.length} {t('studio.lines')}
            </small>
            <h1>{project.name}</h1>
          </div>
          <div className="st-row">
            <select
              aria-label={t('studio.format')}
              value={format}
              onChange={e => {
                if (e.target.value === 'ass') startPositioning();
                setFormat(e.target.value as 'ass' | 'srt');
              }}
            >
              <option value="ass">ASS</option>
              <option value="srt">SRT</option>
            </select>
            <button className="primary" onClick={download}>
              <Download />
              {t('studio.export')}
            </button>
          </div>
        </div>
        <p className="st-hint" role="status">
          {saved ? t('studio.saved') : dirty ? t('studio.pending') : t('studio.safe')}
        </p>
        {error && <p role="alert">{error}</p>}
        <div className="st-editor">
          <div className="st-box">
            <div className="st-stage">
              <div
                className="st-screen"
                style={{ aspectRatio: playing && aspect ? aspect : layout.w / layout.h }}
              >
                {playing ? (
                  <video
                    key={playing.url}
                    ref={video}
                    controls={!positioning}
                    playsInline
                    loop={loop}
                    src={playing.url}
                    onError={() => setError(t('studio.previewError'))}
                    onLoadedMetadata={e => {
                      const v = e.currentTarget;
                      if (v.videoHeight) setAspect(v.videoWidth / v.videoHeight);
                      if (Number.isFinite(v.duration))
                        setPlaying({ ...playing, duration: v.duration * 1000 });
                      v.currentTime = Math.max(0, (cue.start - playing.offset) / 1000);
                      const target = canvas.current;
                      if (target && typeof AudioContext !== 'undefined')
                        waveform(playing.blob, target)
                          .then(() => {
                            if (canvas.current === target) setWave(true);
                          })
                          .catch(() => {});
                    }}
                    onTimeUpdate={e =>
                      setNow(playing.offset + Math.round(e.currentTarget.currentTime * 1000))
                    }
                  />
                ) : (
                  <Clapperboard />
                )}
                {format === 'srt' && <div className="st-sub">{active}</div>}
              </div>
              {format === 'ass' && (
                <PositionLayer
                  key={index}
                  geometry={layout}
                  cues={cues}
                  index={index}
                  ms={playing ? now : cue.start}
                  editing={positioning}
                  change={text => patch({ text, positioned: true })}
                />
              )}
            </div>
            {project.video ? (
              <>
                <div className="st-row">
                  <button disabled={busy || invalid({ ...cue, text: 'x' })} onClick={load}>
                    <Play />
                    {busy ? t('studio.loading') : t('studio.scene')}
                  </button>
                  {playing &&
                    format === 'ass' &&
                    (positioning ? (
                      <button
                        onClick={() => {
                          setPositionMode(false);
                          void video.current
                            ?.play()
                            .catch(() => setError(t('studio.previewError')));
                        }}
                      >
                        <Play />
                        {t('studio.playScene')}
                      </button>
                    ) : (
                      <button onClick={startPositioning}>
                        <Move />
                        {t('studio.adjust')}
                      </button>
                    ))}
                  {project.audio.length > 1 && (
                    <select
                      aria-label={t('studio.audio')}
                      value={audio}
                      onChange={e => {
                        setAudio(Number(e.target.value));
                        setPlaying(undefined);
                      }}
                      disabled={busy}
                    >
                      {project.audio.map((s, i) => (
                        <option key={i} value={i}>
                          {s}
                        </option>
                      ))}
                    </select>
                  )}
                  <button
                    title={t('studio.loop')}
                    aria-label={t('studio.loop')}
                    aria-pressed={loop}
                    className={loop ? 'selected' : ''}
                    onClick={() => setLoop(!loop)}
                  >
                    <Repeat />
                  </button>
                </div>
                {playing && (
                  <div key={playing.url} className="st-wave" hidden={!wave}>
                    <canvas
                      ref={canvas}
                      width="900"
                      height="64"
                      onClick={e => {
                        const b = e.currentTarget.getBoundingClientRect();
                        if (video.current)
                          video.current.currentTime =
                            (((e.clientX - b.left) / b.width) * playing.duration) / 1000;
                      }}
                    />
                    <i
                      style={{
                        left:
                          Math.min(100, ((now - playing.offset) / playing.duration) * 100) + '%',
                      }}
                    />
                  </div>
                )}
                <small>
                  {playing ? time(now) + ' · ' : ''}
                  {t('studio.cost')}
                </small>
              </>
            ) : (
              <small>{t('studio.textOnly')}</small>
            )}
          </div>
          <div className="st-box">
            <div className="st-head">
              <h2>
                <Subtitles />
                {t('studio.line')} {index + 1}
              </h2>
              <div className="st-row">
                <button
                  aria-label={t('studio.prev')}
                  disabled={!index || busy}
                  onClick={() => move(index - 1)}
                >
                  <ChevronLeft />
                </button>
                <button
                  aria-label={t('studio.next')}
                  disabled={index === cues.length - 1 || busy}
                  onClick={() => move(index + 1)}
                >
                  <ChevronRight />
                </button>
              </div>
            </div>
            <div className="st-times">
              {(['start', 'end'] as const).map(field => (
                <label key={field}>
                  {t(field === 'start' ? 'studio.start' : 'studio.end')} · ms
                  <input
                    type="number"
                    step={10}
                    min={0}
                    value={cue[field]}
                    onChange={e => patch({ [field]: Number(e.target.value) })}
                  />
                  <small>{cue[field] >= 0 && time(cue[field])}</small>
                  {playing && (
                    <button onClick={() => patch({ [field]: now })}>{t('studio.mark')}</button>
                  )}
                </label>
              ))}
            </div>
            {(project.doc.ass || format === 'ass' || cue.positioned) && (
              <div className="st-head">
                <small>{t('studio.text')}</small>
                <button
                  type="button"
                  className={showTags ? 'selected' : ''}
                  aria-pressed={showTags}
                  onClick={() => setShowTags(!showTags)}
                >
                  {t('studio.tags')}
                </button>
              </div>
            )}
            <textarea
              rows={4}
              aria-label={t('studio.text')}
              placeholder={t('studio.text')}
              value={cue.text.slice(protectedPrefix.length)}
              onChange={e => patch({ text: protectedPrefix + e.target.value })}
            />
            <div className="st-row">
              <AudioLines />
              <small>
                {invalid(cue)
                  ? t('studio.invalid')
                  : Math.round(
                      (Array.from(visible(cue.text)).length * 1000) / (cue.end - cue.start)
                    ) +
                    ' ' +
                    t('studio.cps')}
              </small>
            </div>
            <small>{t('studio.plain')}</small>
          </div>
        </div>
        <div className="st-box">
          <div className="st-head">
            <input
              type="search"
              value={query}
              placeholder={t('studio.find')}
              aria-label={t('studio.find')}
              onChange={e => {
                setQuery(e.target.value);
                setPage(0);
              }}
            />
            <div className="st-row">
              <button
                disabled={!current}
                aria-label={t('studio.prev')}
                onClick={() => setPage(current - 1)}
              >
                <ChevronLeft />
              </button>
              {current + 1} / {pages}
              <button
                disabled={current >= pages - 1}
                aria-label={t('studio.next')}
                onClick={() => setPage(current + 1)}
              >
                <ChevronRight />
              </button>
            </div>
          </div>
          <div className="st-list" key={current}>
            {filtered.slice(current * 50, current * 50 + 50).map(({ c, i }) => (
              <button
                key={i}
                disabled={busy}
                className={index === i ? 'selected' : ''}
                onClick={() => move(i)}
              >
                <b>{i + 1}</b>
                <small>{time(c.start)}</small>
                <span>{visible(c.text) || '…'}</span>
              </button>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
