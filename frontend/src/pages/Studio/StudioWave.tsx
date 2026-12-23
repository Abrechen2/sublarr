import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Lock, Magnet, ZoomIn, ZoomOut } from 'lucide-react';
import { type Cue, time, visible } from './document';
import { ranges, retime, type Edge } from './waveRanges';

import type { Evidence, Span } from './analysis';
type Props = {
  evidence?: Evidence;
  uncovered?: Span[];
  from: number;
  duration: number;
  now: number;
  active: number;
  cues: Cue[];
  waveform: ReactNode;
  running: boolean;
  pause: () => void;
  ass: boolean;
  busy: boolean;
  select: (index: number) => void;
  commit: (start: number, end: number) => void;
};
type Drag = { x: number; edge: Edge; start: number; end: number; moved: boolean };

export function StudioWave({
  evidence,
  uncovered,
  from,
  duration,
  now,
  active,
  cues,
  waveform,
  running,
  pause,
  ass,
  busy,
  select,
  commit,
}: Props) {
  const { t } = useTranslation('common');
  const [zoom, setZoom] = useState(1);
  const [magnet, setMagnet] = useState(true);
  const [drag, setDrag] = useState<Drag>();
  const viewport = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const cue = cues[active];
  useEffect(() => setDrag(undefined), [active, from, cues]);
  const to = from + duration;
  const boxes = useMemo(() => ranges(cues, from, to), [cues, from, to]);
  const anchors = useMemo(
    () =>
      magnet ? boxes.filter(b => b.index !== active).flatMap(({ cue: c }) => [c.start, c.end]) : [],
    [boxes, magnet, active]
  );
  const markers = useMemo(
    () => ({
      scenesMs: evidence?.scenes?.filter(ms => ms >= from && ms <= to),
      speechEdgesMs: evidence?.speech
        ?.flatMap(s => [s.start, s.end])
        .filter(ms => ms >= from && ms <= to),
    }),
    [from, to, evidence]
  );
  const at = Math.min(1, Math.max(0, (now - from) / duration));
  useEffect(() => {
    const v = viewport.current;
    if (!v || drag) return;
    const px = at * v.scrollWidth;
    if (px < v.scrollLeft || px > v.scrollLeft + v.clientWidth - 4)
      v.scrollLeft = px - v.clientWidth * 0.3;
  }, [at, drag, zoom]);
  const preview = (d: Drag, x: number, alt: boolean) => {
    if (!d.moved && Math.abs(x - d.x) < 3) return d;
    const delta = (duration * (x - d.x)) / (inner.current?.clientWidth || 1);
    return {
      ...d,
      moved: true,
      ...retime(
        cue,
        d.edge,
        delta,
        from,
        to,
        alt ? [] : anchors,
        ass ? 10 : 1,
        magnet && !alt ? markers : undefined
      ),
    };
  };
  const position = (start: number, end: number) => ({
    left: (100 * (start - from)) / duration + '%',
    width: (100 * (end - start)) / duration + '%',
  });
  return (
    <section className="st-wave-panel" aria-label={t('studio.wave')}>
      <div className="st-row">
        <strong>{t('studio.wave')}</strong>
        {evidence?.speech?.length ? <small>{t('studio.speechLegend')}</small> : null}
        {evidence?.scenes?.length ? <small>{t('studio.sceneLegend')}</small> : null}
        <small>
          {time(drag?.start ?? cue.start)} – {time(drag?.end ?? cue.end)}
        </small>
        <button
          title={t('studio.snapHint')}
          aria-pressed={magnet}
          onClick={() => setMagnet(!magnet)}
        >
          <Magnet />
          {t('studio.snapCues')}
        </button>
        <button
          aria-label={t('studio.zoomOut')}
          disabled={zoom === 1}
          onClick={() => setZoom(zoom / 2)}
        >
          <ZoomOut />
        </button>
        <small>{zoom}×</small>
        <button
          aria-label={t('studio.zoomIn')}
          disabled={zoom === 8}
          onClick={() => setZoom(zoom * 2)}
        >
          <ZoomIn />
        </button>
      </div>
      <div ref={viewport} className="st-wave-window">
        <div ref={inner} className="st-wave-inner" style={{ width: zoom * 100 + '%' }}>
          <div className="st-wave-scale">
            {Array.from({ length: 5 * zoom }, (_, i) => (
              <span key={i}>
                {
                  time(from + Math.floor((duration * i) / (5 * zoom)))
                    .split('.')[0]
                    .split(',')[0]
                }
              </span>
            ))}
          </div>
          <div
            className="st-wave-lanes"
            style={{ height: 32 * (1 + boxes.reduce((m, b) => Math.max(m, b.lane), 0)) }}
          >
            {boxes.map(({ cue: c, index, lane, left, width }) => {
              const selected = index === active;
              const label = index + 1 + ' · ' + visible(c.text);
              const span =
                selected && drag
                  ? position(drag.start, drag.end)
                  : { left: left + '%', width: width + '%' };
              return (
                <button
                  type="button"
                  key={c.id ?? index}
                  className="st-wave-block"
                  style={{ ...span, top: 32 * lane }}
                  aria-pressed={selected}
                  title={label + ' · ' + time(c.start) + ' – ' + time(c.end)}
                  aria-label={label}
                  disabled={busy}
                  onClick={e => {
                    if (!selected || e.detail === 0) select(index);
                  }}
                  onPointerDown={e => {
                    if (!selected || c.locked || busy || e.button !== 0) return;
                    const edge = ((e.target as HTMLElement).dataset.edge || 'move') as Edge;
                    if (edge === 'move' && (c.start < from || c.end > to)) return;
                    pause();
                    e.currentTarget.setPointerCapture(e.pointerId);
                    setDrag({ x: e.clientX, edge, start: c.start, end: c.end, moved: false });
                  }}
                  onPointerMove={e => {
                    if (selected && drag && e.currentTarget.hasPointerCapture(e.pointerId))
                      setDrag(preview(drag, e.clientX, e.altKey));
                  }}
                  onPointerCancel={() => setDrag(undefined)}
                  onLostPointerCapture={() => setDrag(undefined)}
                  onPointerUp={e => {
                    if (!selected || !drag || !e.currentTarget.hasPointerCapture(e.pointerId))
                      return;
                    const d = preview(drag, e.clientX, e.altKey);
                    setDrag(undefined);
                    if (!d.moved) select(index);
                    else if (d.start !== c.start || d.end !== c.end) commit(d.start, d.end);
                  }}
                >
                  {selected && !c.locked && c.start >= from && (
                    <span className="st-grip" data-edge="start" title={t('studio.start')} />
                  )}
                  {c.locked && <Lock />}
                  <bdi>{label}</bdi>
                  {selected && !c.locked && c.end <= to && (
                    <span className="st-grip" data-edge="end" title={t('studio.end')} />
                  )}
                </button>
              );
            })}
          </div>
          {waveform}
          <div className="st-wave-shading">
            {boxes.map(b => (
              <span
                key={b.cue.id ?? b.index}
                className={b.index === active ? 'active' : ''}
                style={
                  b.index === active && drag
                    ? position(drag.start, drag.end)
                    : { left: b.left + '%', width: b.width + '%' }
                }
              />
            ))}
          </div>
          <div className="qa-markers" aria-hidden>
            {[evidence?.speech, uncovered].map((list, i) =>
              list
                ?.filter(s => s.end > from && s.start < to)
                .map((s, k) => (
                  <i
                    key={i + '-' + k}
                    className={i ? 'gap' : ''}
                    style={position(Math.max(from, s.start), Math.min(to, s.end))}
                  />
                ))
            )}
            {markers.scenesMs?.map((ms, k) => (
              <b key={k} style={{ left: ((ms - from) * 100) / duration + '%' }} />
            ))}
          </div>
          <div className="st-wave-head" style={{ left: at * 100 + '%' }} />
        </div>
      </div>
      <small>
        {cue.locked ? t('studio.lockedWave') : running ? t('studio.wave') : t('studio.waveHelp')}
      </small>
    </section>
  );
}
