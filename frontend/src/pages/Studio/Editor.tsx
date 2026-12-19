import { useMemo, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Languages,
  ArrowLeft,
  Download,
  FilePlus2,
  Trash2,
  Undo2,
  Subtitles,
  AudioLines,
  ChevronLeft,
  ChevronRight,
  Clapperboard,
} from 'lucide-react';
import { Assistant } from './Assistant';
import { usePlayback } from './usePlayback';
import type { Project } from './index';
import { dialogue, editDialogue, invalid, serialize, time, visible, type Cue } from './document';

import { PositionLayer } from './PositionLayer';
import { geometry } from './placement';

export default function Editor({ project, close }: { project: Project; close: () => void }) {
  const { t } = useTranslation('common');
  const [cues, setCues] = useState(project.doc.cues);
  const [index, setIndex] = useState(0);
  const [history, setHistory] = useState<{ cues: Cue[]; index: number }[]>([]);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [format, setFormat] = useState<'ass' | 'srt'>(project.doc.ass ? 'ass' : 'srt');
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState(false);
  const cue = cues[index];
  const layout = useMemo(() => geometry(project.doc.ass), [project.doc.ass]);
  const player = usePlayback(project, cue);
  const { loaded: playing, now, busy, aspect } = player;
  const [assistant, setAssistant] = useState(false);
  const [raw, setRaw] = useState(false);
  const [source, setSource] = useState(false);
  const positioning =
    format === 'ass' &&
    !player.running &&
    !busy &&
    (!playing || (now >= cue.start && now < cue.end));
  const output = useMemo(() => {
    if (!source) return '';
    try {
      return serialize({ ...project.doc, cues }, format);
    } catch {
      return null;
    }
  }, [source, project.doc, cues, format]);
  const [page, setPage] = useState(0);
  const filtered = cues
    .map((c, i) => ({ c, i }))
    .filter(({ c }) => dialogue(c.text).toLowerCase().includes(query.toLowerCase()));
  const pages = Math.max(1, Math.ceil(filtered.length / 50));
  const current = Math.min(page, pages - 1);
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
    if (playing || busy) void player.seek(cues[i].start);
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
  const currentLine = playing ? cues.findIndex(c => c.start <= now && now < c.end) : -1;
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
            if (playing) void player.seek(start);
          }}
        >
          <FilePlus2 />
          {t('studio.add')}
        </button>
        <button
          disabled={busy}
          onClick={() => {
            player.pause();
            setAssistant(true);
          }}
        >
          <Languages />
          {t('studio.assist')}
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
            if (playing && old.index !== index) void player.seek(old.cues[old.index].start);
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
            if (playing) void player.seek(cues[index + 1]?.start ?? cues[index - 1].start);
          }}
        >
          <Trash2 />
          {t('studio.remove')}
        </button>
      </aside>
      {assistant && (
        <Assistant
          project={project}
          index={index}
          cues={cues}
          audio={player.audio}
          close={() => setAssistant(false)}
          apply={draft => {
            edit(draft.rows, draft.focus);
            setQuery('');
            setPage(Math.floor(draft.focus / 50));
            setAssistant(false);
            if (playing) void player.seek(draft.rows[draft.focus].start);
          }}
        />
      )}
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
                setFormat(e.target.value as 'ass' | 'srt');
              }}
            >
              <option value="ass">ASS</option>
              <option value="srt">SRT</option>
            </select>
            <button aria-expanded={source} onClick={() => setSource(!source)}>
              {t('studio.fileSource')}
            </button>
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
        {source && (
          <div className="st-box st-raw">
            {output === null ? (
              <p role="alert">{t('studio.invalid')}</p>
            ) : (
              <textarea aria-label={t('studio.fileSource')} readOnly rows={9} value={output} />
            )}
          </div>
        )}
        <div className="st-editor">
          <div className="st-box">
            <div className="st-stage">
              <div
                className="st-screen"
                style={{ aspectRatio: playing && aspect ? aspect : layout.w / layout.h }}
              >
                {player.screen}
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
              {player.controls}
            </div>
            {currentLine >= 0 && currentLine !== index && !busy && (
              <button
                onClick={() => {
                  setIndex(currentLine);
                  setQuery('');
                  setPage(Math.floor(currentLine / 50));
                  void player.seek(now);
                }}
              >
                {t('studio.useLine', { number: currentLine + 1 })}
              </button>
            )}
            {playing &&
              currentLine < 0 &&
              format === 'ass' &&
              !positioning &&
              !player.running &&
              !busy && (
                <button onClick={() => void player.seek(cue.start)}>{t('studio.adjust')}</button>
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
            <div className="st-head">
              <small>{t('studio.text')}</small>
              <button type="button" aria-expanded={raw} onClick={() => setRaw(!raw)}>
                {t('studio.tags')}
              </button>
            </div>
            <textarea
              rows={4}
              aria-label={t('studio.text')}
              placeholder={t('studio.text')}
              value={dialogue(cue.text)}
              onChange={e => patch({ text: editDialogue(cue.text, e.target.value) })}
            />
            {raw && (
              <label className="st-raw">
                {t('studio.rawLine')}
                <textarea
                  spellCheck={false}
                  rows={3}
                  value={format === 'ass' ? cue.text.replace(/\n/g, '\\N') : cue.text}
                  onChange={e =>
                    patch({
                      text:
                        format === 'ass' ? e.target.value.replace(/\\N/g, '\n') : e.target.value,
                      positioned: format === 'ass' || cue.positioned,
                    })
                  }
                />
              </label>
            )}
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
