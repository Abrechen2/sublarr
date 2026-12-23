import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Play,
  Pause,
  Repeat,
  Volume2,
  VolumeX,
  RotateCcw,
  RotateCw,
  Crosshair,
  Clapperboard,
} from 'lucide-react';
import { api } from '@/api/core';
import type { Project } from './index';
import { time, type Cue } from './document';

const windowMs = 10000;
type Clip = {
  blob: Blob;
  offset: number;
  duration: number;
  url: string;
  start: number;
  resume: boolean;
};
type Pending = {
  offset: number;
  audio: number;
  controller: AbortController;
  data: Promise<Blob | null>;
};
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
export function usePlayback(project: Project, cue: Cue, initialAudio = 0, initialTime?: number) {
  const { t } = useTranslation('common');
  const [clip, setClip] = useState<Clip>();
  const clipUrl = clip?.url;
  const [now, setNow] = useState(0);
  const [total, setTotal] = useState(0);
  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState(false);
  const [audio, setAudio] = useState(initialAudio);
  const [speed, setSpeed] = useState(1);
  const [pad, setPad] = useState(0);
  const [loop, setLoop] = useState(false);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [wave, setWave] = useState(true);
  const [aspect, setAspect] = useState<number>();
  const [scrub, setScrub] = useState<number>();
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const pending = useRef<Pending | null>(null);
  const serial = useRef(0);
  useEffect(
    () => () => {
      serial.current++;
      pending.current?.controller.abort();
    },
    []
  );
  useEffect(
    () => () => {
      if (clipUrl) URL.revokeObjectURL(clipUrl);
    },
    [clipUrl]
  );
  function fetchClip(offset: number, track: number) {
    const active = pending.current;
    if (active && active.offset === offset && active.audio === track) return active.data;
    active?.controller.abort();
    const controller = new AbortController();
    const data = api
      .post<Blob>(
        '/studio/preview',
        { path: project.video, start_ms: offset, audio: track, include_duration: !total },
        { responseType: 'blob', timeout: 60000, signal: controller.signal }
      )
      .then(response => {
        const duration = Number(response.headers['x-studio-duration-ms']);
        if (!controller.signal.aborted && duration > 0) setTotal(duration);
        return response.data;
      })
      .catch(() => null);
    pending.current = { offset, audio: track, controller, data };
    return data;
  }
  function play() {
    void video.current?.play().catch(e => {
      if (e.name !== 'AbortError') setError(true);
    });
  }
  async function seek(ms: number, resume = false, track = audio) {
    if (!project.video) return;
    const id = ++serial.current;
    const start = Math.max(0, Math.min(Math.round(ms), total ? total - 1 : 86400000));
    setError(false);
    const v = video.current;
    if (
      clip &&
      v &&
      track === audio &&
      start >= clip.offset &&
      start < clip.offset + clip.duration
    ) {
      setBusy(false);
      if (!resume) v.pause();
      v.currentTime = (start - clip.offset) / 1000;
      setNow(start);
      if (resume) play();
      return;
    }
    v?.pause();
    setBusy(true);
    const offset = clip && start === clip.offset + windowMs ? start : Math.max(0, start - 1000);
    const blob = await fetchClip(offset, track);
    if (id !== serial.current) return;
    pending.current = null;
    setBusy(false);
    if (!blob) {
      setError(true);
      return;
    }
    setAudio(track);
    setWave(false);
    setNow(start);
    setClip({ blob, url: URL.createObjectURL(blob), offset, duration: windowMs, start, resume });
  }
  function toggle() {
    if (!clip) void seek(initialTime ?? cue.start, true);
    else if (running) video.current?.pause();
    else if (video.current?.ended) void seek(0, true);
    else play();
  }
  const next = clip ? clip.offset + windowMs : 0;
  const more = !!total && next < total - 50;
  const canLoop = cue.end > cue.start && cue.start >= 0 && (!total || cue.end <= total);
  const screen = clip ? (
    <video
      key={clip.url}
      ref={video}
      playsInline
      muted={muted}
      src={clip.url}
      onError={() => setError(true)}
      onPlay={() => setRunning(true)}
      onPause={() => setRunning(false)}
      onLoadedMetadata={e => {
        const v = e.currentTarget;
        if (v.videoHeight) setAspect(v.videoWidth / v.videoHeight);
        v.volume = volume;
        v.playbackRate = speed;
        v.currentTime = Math.max(0, (clip.start - clip.offset) / 1000);
        if (Number.isFinite(v.duration) && v.duration > 0) {
          setClip(old =>
            old?.url === clip.url
              ? { ...old, duration: Math.min(windowMs, Math.round(v.duration * 1000)) }
              : old
          );
        }
        const target = canvas.current;
        if (target && typeof AudioContext !== 'undefined')
          waveform(clip.blob, target)
            .then(() => {
              if (canvas.current === target) setWave(true);
            })
            .catch(() => {});
        if (clip.resume) play();
      }}
      onTimeUpdate={e => {
        const v = e.currentTarget;
        const instant = clip.offset + Math.round(v.currentTime * 1000);
        setNow(instant);
        if (v.paused || busy) return;
        if (loop && canLoop && instant >= cue.end + pad) {
          void seek(Math.max(0, cue.start - pad), true);
          return;
        }
        if (more && instant >= next - 6500 && (!loop || cue.end + pad > next))
          void fetchClip(next, audio);
      }}
      onEnded={() => {
        if (loop && canLoop && (cue.end + pad <= next || !more))
          void seek(Math.max(0, cue.start - pad), true);
        else if (more) void seek(next, true);
        else setRunning(false);
      }}
    />
  ) : (
    <Clapperboard />
  );
  const button = (
    label: string,
    icon: React.ReactNode,
    action: () => void,
    disabled = false,
    pressed?: boolean
  ) => (
    <button
      type="button"
      disabled={busy || disabled}
      aria-label={label}
      title={label}
      aria-pressed={pressed}
      className={pressed ? 'selected' : ''}
      onClick={action}
    >
      {icon}
    </button>
  );
  const controls = project.video ? (
    <div className="st-transport">
      {clip && (
        <div className="st-timeline">
          <small>{time(scrub ?? now)}</small>
          {total > 0 && (
            <>
              <input
                aria-label={t('studio.timeline')}
                type="range"
                min={0}
                max={total - 1}
                step={1}
                value={scrub ?? Math.min(now, total - 1)}
                onChange={e => setScrub(e.target.valueAsNumber)}
                onPointerDown={e => e.currentTarget.setPointerCapture(e.pointerId)}
                onPointerUp={e => {
                  setScrub(undefined);
                  void seek(e.currentTarget.valueAsNumber, running);
                }}
                onPointerCancel={() => setScrub(undefined)}
                onKeyDown={e => {
                  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
                    e.preventDefault();
                    const delta = (e.shiftKey ? 10000 : 1000) * (e.key === 'ArrowLeft' ? -1 : 1);
                    setScrub(Math.max(0, Math.min(total - 1, (scrub ?? now) + delta)));
                  }
                }}
                onKeyUp={e => {
                  if (scrub !== undefined) {
                    setScrub(undefined);
                    void seek(e.currentTarget.valueAsNumber, running);
                  }
                }}
                onBlur={() => setScrub(undefined)}
              />
              <small>{time(total)}</small>
            </>
          )}
          {!total && <small>{t('studio.noDuration')}</small>}
        </div>
      )}
      <div className="st-row">
        <button className="primary" disabled={busy} onClick={toggle}>
          {running ? <Pause /> : <Play />}
          {busy ? t('studio.loading') : running ? t('studio.pause') : t('studio.playScene')}
        </button>
        {button(t('studio.backSecond'), <RotateCcw />, () => void seek(now - 1000, running), !clip)}
        {button(
          t('studio.forwardSecond'),
          <RotateCw />,
          () => void seek(now + 1000, running),
          !clip
        )}
        {button(t('studio.jump'), <Crosshair />, () => void seek(cue.start))}
        {button(
          t('studio.loop'),
          <Repeat />,
          () => {
            setLoop(!loop);
            if (!loop) void seek(Math.max(0, cue.start - pad), true);
          },
          !canLoop,
          loop
        )}
        <select
          value={pad}
          aria-label={t('studio.padding')}
          onChange={e => setPad(Number(e.target.value))}
        >
          {[0, 250, 500, 1000, 2000].map(n => (
            <option key={n} value={n}>
              ±{n} ms
            </option>
          ))}
        </select>
        {button(
          t('studio.mute'),
          muted ? <VolumeX /> : <Volume2 />,
          () => setMuted(!muted),
          false,
          muted
        )}
        <input
          aria-label={t('studio.volume')}
          type="range"
          min="0"
          max="1"
          step="0.05"
          value={muted ? 0 : volume}
          onChange={e => {
            const next = e.currentTarget.valueAsNumber;
            setMuted(false);
            setVolume(next);
            if (video.current) video.current.volume = next;
          }}
        />
        <select
          value={speed}
          aria-label={t('studio.speed')}
          onChange={e => {
            const value = Number(e.target.value);
            setSpeed(value);
            if (video.current) video.current.playbackRate = value;
          }}
        >
          {[0.5, 0.75, 1, 1.25, 1.5].map(x => (
            <option key={x} value={x}>
              {x}×
            </option>
          ))}
        </select>
        {project.audio.length > 1 && (
          <select
            aria-label={t('studio.audio')}
            value={audio}
            disabled={busy}
            onChange={e => {
              const track = Number(e.target.value);
              if (clip) void seek(now, running, track);
              else setAudio(track);
            }}
          >
            {project.audio.map((s, i) => (
              <option key={i} value={i}>
                {s}
              </option>
            ))}
          </select>
        )}
      </div>
      {error && <p role="alert">{t('studio.previewError')}</p>}
    </div>
  ) : (
    <small className="st-transport">{t('studio.textOnly')}</small>
  );
  return {
    audio,
    pause: () => video.current?.pause(),
    screen,
    controls,
    from: clip?.offset ?? 0,
    duration: clip
      ? Math.max(1, Math.min(clip.duration, total ? total - clip.offset : windowMs))
      : 0,
    waveform: clip && (
      <div key={clip.url} className="st-wave" hidden={!wave}>
        <canvas
          ref={canvas}
          width="900"
          height="64"
          title={t('studio.wave')}
          onClick={e => {
            const b = e.currentTarget.getBoundingClientRect();
            void seek(
              clip.offset +
                ((e.clientX - b.left) / b.width) *
                  Math.min(clip.duration, total ? total - clip.offset : windowMs),
              running
            );
          }}
        />
      </div>
    ),
    aspect,
    now,
    loaded: !!clip,
    running,
    busy,
    seek,
  };
}
