import { useRef, useState, type PointerEvent, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { Move, RotateCcw } from 'lucide-react';
import { visible, type Cue } from './document';
import {
  anchor,
  placement,
  preset,
  positionText,
  resetPosition,
  styleText,
  type Geometry,
  type Point,
} from './placement';

type LayerProps = {
  dir?: 'rtl' | 'ltr' | 'auto';
  geometry: Geometry;
  cues: Cue[];
  index: number;
  ms: number;
  editing: boolean;
  change: (text: string) => void;
};
type Drag = {
  id: number;
  start: Point;
  initial: Point;
  next: Point;
  width: number;
  height: number;
};
const limit = (n: number, max: number) => Math.min(max, Math.max(0, Math.round(n)));
export function PositionLayer({
  dir = 'auto',
  geometry: g,
  cues,
  index,
  ms,
  editing,
  change,
}: LayerProps) {
  const { t } = useTranslation('common');
  const gesture = useRef<Drag | null>(null);
  const [temporary, setTemporary] = useState<Point>();
  const selected = cues[index];
  const pos = placement(g, selected, ms);
  const here = temporary ?? pos.point;
  function place(next: Point, align?: number) {
    const text = positionText(selected.text, pos, next, align);
    if (text !== selected.text) change(text);
  }
  function start(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0 || !e.isPrimary || gesture.current) return;
    const screen = e.currentTarget.parentElement!.getBoundingClientRect();
    e.currentTarget.setPointerCapture(e.pointerId);
    e.currentTarget.focus({ preventScroll: true });
    gesture.current = {
      id: e.pointerId,
      start: { x: e.clientX, y: e.clientY },
      initial: here,
      next: here,
      width: screen.width,
      height: screen.height,
    };
  }
  function drag(e: PointerEvent<HTMLDivElement>) {
    const d = gesture.current;
    if (!d || d.id !== e.pointerId) return;
    d.next = {
      x: limit(d.initial.x + ((e.clientX - d.start.x) * g.w) / d.width, g.w),
      y: limit(d.initial.y + ((e.clientY - d.start.y) * g.h) / d.height, g.h),
    };
    setTemporary(d.next);
  }
  function end(e: PointerEvent<HTMLDivElement>) {
    const d = gesture.current;
    if (!d || d.id !== e.pointerId) return;
    gesture.current = null;
    setTemporary(undefined);
    if (e.type === 'pointerup' && (d.next.x !== d.initial.x || d.next.y !== d.initial.y))
      place(d.next);
  }
  const displayed = cues.flatMap((c, i) =>
    (i === index && editing) || (c.start <= ms && ms < c.end) ? [i] : []
  );
  return (
    <>
      <div className="st-positions">
        {displayed.map(i => {
          const c = cues[i],
            p = i === index ? pos : placement(g, c, ms);
          const point = i === index ? here : p.point;
          const a = anchor(p.align);
          const draggable = i === index && editing && !p.unsafe;
          const label = visible(c.text);
          if (!label.trim() && !draggable) return null;
          const style: CSSProperties = {
            left: (point.x / g.w) * 100 + '%',
            top: (point.y / g.h) * 100 + '%',
            transform: 'translate(' + -a.x * 100 + '%,' + -a.y * 100 + '%)',
            textAlign: a.x === 0 ? 'left' : a.x === 1 ? 'right' : 'center',
            color: p.color,
            fontSize: 'clamp(11px,' + (p.size / g.h) * 86 + 'cqh,72px)',
          };
          return (
            <div
              key={i}
              style={style}
              dir={dir}
              className={'st-caption' + (draggable ? ' st-grab' : '')}
              {...(draggable
                ? {
                    role: 'button',
                    tabIndex: 0,
                    'aria-label': t('studio.drag'),
                    onPointerDown: start,
                    onPointerMove: drag,
                    onPointerUp: end,
                    onPointerCancel: end,
                    onLostPointerCapture: end,
                    onKeyDown: (event: React.KeyboardEvent<HTMLDivElement>) => {
                      if (event.key === 'Escape') {
                        gesture.current = null;
                        setTemporary(undefined);
                        return;
                      }
                      const dx =
                        Number(event.key === 'ArrowRight') - Number(event.key === 'ArrowLeft');
                      const dy =
                        Number(event.key === 'ArrowDown') - Number(event.key === 'ArrowUp');
                      if (!(dx || dy)) return;
                      event.preventDefault();
                      event.stopPropagation();
                      const step = event.shiftKey ? 10 : 1;
                      place({
                        x: limit(here.x + step * dx, g.w),
                        y: limit(here.y + step * dy, g.h),
                      });
                    },
                  }
                : {})}
            >
              {label || t('studio.text')}
              {draggable && <i style={{ left: a.x * 100 + '%', top: a.y * 100 + '%' }} />}
            </div>
          );
        })}
      </div>
      {editing && (
        <div className="st-position-controls">
          {pos.unsafe ? (
            <small>{t('studio.protected')}</small>
          ) : (
            <>
              <div className="st-coordinates">
                <div role="group" aria-label={t('studio.presets')} className="st-presets">
                  {[7, 8, 9, 4, 5, 6, 1, 2, 3].map(n => (
                    <button
                      type="button"
                      key={n}
                      aria-label={t('studio.presets') + ' ' + n}
                      aria-pressed={pos.align === n}
                      disabled={pos.motion}
                      onClick={() => place(preset(g, n), n)}
                    >
                      <i />
                    </button>
                  ))}
                </div>
                {(['x', 'y'] as const).map(axis => (
                  <label key={axis}>
                    {axis.toUpperCase()}
                    <input
                      type="number"
                      step={1}
                      value={Math.round(here[axis])}
                      onChange={e => {
                        const n = e.currentTarget.valueAsNumber;
                        if (Number.isFinite(n))
                          place({ ...here, [axis]: limit(n, axis === 'x' ? g.w : g.h) });
                      }}
                    />
                  </label>
                ))}
                <button
                  type="button"
                  title={t('studio.resetPosition')}
                  aria-label={t('studio.resetPosition')}
                  disabled={pos.motion || (!pos.explicit && !pos.hasAlign)}
                  onClick={() => change(resetPosition(selected.text))}
                >
                  <RotateCcw />
                </button>
              </div>
              {!pos.mixed && (
                <div className="st-appearance">
                  <label>
                    {t('studio.fontSize')}
                    <input
                      key={pos.size}
                      type="number"
                      min={1}
                      max={1000}
                      defaultValue={pos.size}
                      onKeyDown={e => {
                        if (e.key === 'Enter') e.currentTarget.blur();
                      }}
                      onBlur={e => {
                        const result = styleText(selected.text, {
                          size: e.currentTarget.valueAsNumber,
                        });
                        if (e.currentTarget.valueAsNumber !== pos.size && result !== selected.text)
                          change(result);
                        else e.currentTarget.value = String(pos.size);
                      }}
                    />
                  </label>
                  <label>
                    {t('studio.color')}
                    <input
                      type="color"
                      value={pos.color}
                      onChange={e => change(styleText(selected.text, { color: e.target.value }))}
                    />
                  </label>
                  <button
                    aria-label={t('studio.resetStyle')}
                    title={t('studio.resetStyle')}
                    disabled={!pos.overridden}
                    onClick={() => change(styleText(selected.text, 'reset'))}
                  >
                    <RotateCcw />
                  </button>
                </div>
              )}
              <small>
                <Move /> {g.w} × {g.h} · {pos.motion ? t('studio.motion') : t('studio.drag')}
              </small>
            </>
          )}
        </div>
      )}
    </>
  );
}
