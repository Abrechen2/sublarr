import { Delivery } from './Delivery';
import { countText, direction, isTag, type Direction } from './language';
import { useSupportedLanguages } from '@/hooks/system/core';
import { transferKaraoke } from './effects';
import { ServerExport } from './ServerExport';
import { useMemo, useEffect, useState, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Languages,
  ArrowLeft,
  Download,
  FilePlus2,
  Trash2,
  Undo2,
  Redo2,
  Lock,
  Unlock,
  Copy,
  Scissors,
  Combine,
  Subtitles,
  AudioLines,
  ChevronLeft,
  ChevronRight,
  Clapperboard,
} from 'lucide-react';
import { useBook } from './useBook';
import {
  change,
  addTrack,
  findings,
  splitLine,
  uid,
  roles,
  replaceInTrack,
  type Snapshot,
  type Track,
} from './workspace';
import { Design } from './Design';
import { Assistant } from './Assistant';
import { usePlayback } from './usePlayback';
import type { Project } from './index';
import { dialogue, editDialogue, invalid, serialize, time, visible, type Cue } from './document';

import { PositionLayer } from './PositionLayer';
import { geometry } from './placement';

export default function Editor({
  project,
  close,
  resume,
}: {
  project: Project;
  close: () => void;
  resume?: Snapshot;
}) {
  const { t } = useTranslation('common');
  const {
    book,
    setBook,
    commit,
    history,
    future,
    query,
    setQuery,
    state,
    id,
    clockRef,
    track,
    index,
    format,
    doc,
    cues,
    page,
    setPage,
    edit,
    update,
    setIndex,
    travel,
    fork,
  } = useBook(project, resume);
  const [issuesOnly, showIssues] = useState(false);
  const [focus, setFocus] = useState(false);
  const [compare, setCompare] = useState('');
  const [search, find] = useState('');
  const [replacement, replace] = useState('');
  const [excluded, exclude] = useState<number[]>([]);
  const [shift, offset] = useState(0);
  const input = useRef<HTMLTextAreaElement>(null);
  const { data: languages = [] } = useSupportedLanguages();
  const dir = direction(track.lang, track.direction);
  const parent = book.tracks.find(tr => tr.id === track.parent);
  const problems = useMemo(() => findings(track, parent), [track, parent]);
  const dirty = state !== 'stored';
  const [saved, setSaved] = useState(false);
  useEffect(() => setSaved(false), [book]);
  const [error, setError] = useState('');
  const cue = cues[index];
  const layout = useMemo(() => geometry(doc.ass), [doc.ass]);
  const player = usePlayback(project, cue, resume?.audio, resume?.at);
  const { loaded: playing, now, busy, aspect } = player;
  useEffect(() => {
    clockRef.current = { at: playing ? now : cue.start, audio: player.audio };
  }, [clockRef, playing, now, player.audio, cue.start]);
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
      return serialize({ ...doc, cues }, format);
    } catch {
      return null;
    }
  }, [source, doc, cues, format]);

  const filtered = cues
    .map((c, i) => ({ c, i }))
    .filter(
      ({ c, i }) =>
        (!issuesOnly || problems[i].length) &&
        dialogue(c.text).toLowerCase().includes(query.toLowerCase())
    );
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
  function patch(changes: Partial<Cue>) {
    if (cue.locked && changes.locked !== false) return;
    edit(cues.map((c, i) => (i === index ? { ...c, accepted: false, ...changes } : c)));
  }
  function move(i: number) {
    showIssues(false);
    setIndex(i);
    setError('');
    setQuery('');
    setPage(Math.floor(i / 50));
    if (playing || busy) void player.seek(cues[i].start);
  }
  function resetView(i: number) {
    showIssues(false);
    setQuery('');
    setPage(Math.floor(i / 50));
    exclude([]);
    find('');
    setCompare('');
    setError('');
  }
  function undo(redo = false) {
    const tr = travel(redo);
    if (!tr) return;
    resetView(tr.index);
    if (playing && tr.index !== index) void player.seek(tr.doc.cues[tr.index].start);
  }
  function switchTo(i: number) {
    const tr = book.tracks[i];
    const linked = tr.doc.cues.findIndex(c => c.id === cue.from || c.from === cue.id);
    const match =
      linked >= 0 ? linked : tr.doc.cues.findIndex(c => c.start <= cue.start && c.end > cue.start);
    const next = match < 0 ? tr.index : match;
    setBook(change({ ...book, active: i }, { index: next }));
    resetView(next);
  }
  function insert(items: Cue[], count: number, focus: number) {
    const target = index + focus;
    edit([...cues.slice(0, index), ...items, ...cues.slice(index + count)], target);
    resetView(target);
    if (playing) void player.seek(items[focus].start);
  }
  function step() {
    const next = problems.findIndex((p, i) => i > index && p.length);
    const target = next < 0 ? problems.findIndex(p => p.length) : next;
    if (target >= 0) move(target);
  }
  const refTrack = book.tracks.find(x => x.id === compare) ?? parent;
  const refLine =
    refTrack?.doc.cues.find(c => c.id === cue.from || c.from === cue.id) ??
    refTrack?.doc.cues.find(c => c.start <= cue.start && c.end > cue.start);
  function label(tr: Track, i: number) {
    return (
      i +
      1 +
      ' · ' +
      (tr.lang || '—') +
      ' · ' +
      t(`studio.${tr.role}`) +
      ' · ' +
      tr.format.toUpperCase()
    );
  }
  async function archive() {
    if (!confirm(t('studio.archiveWarn'))) return;
    try {
      const { pack } = await import('./archive');
      const link = document.createElement('a');
      link.href = URL.createObjectURL(
        new Blob([new Uint8Array(pack(book.tracks))], { type: 'application/zip' })
      );
      link.download = project.name.replace(/\.(ass|srt)$/i, '') + '.studio.zip';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    } catch {
      setError(t('studio.invalid'));
    }
  }
  function download() {
    try {
      const content = serialize({ ...doc, cues }, format);
      if (
        (Boolean(doc.ass) !== (format === 'ass') ||
          (format === 'srt' && cues.some(c => c.positioned))) &&
        !window.confirm(t('studio.loss'))
      )
        return;
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
      link.download =
        project.name.replace(/\.(ass|srt)$/i, '') +
        '.studio.' +
        (track.lang ? track.lang + '.' : '') +
        (track.role === 'dialog' ? '' : track.role + '.') +
        format;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      setSaved(true);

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
    <div
      className={'studio editing' + (focus ? ' st-focus' : '')}
      onKeyDown={e => {
        if (e.nativeEvent.isComposing || assistant || e.target instanceof HTMLDialogElement) return;
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
          e.preventDefault();
          undo(e.shiftKey);
        }
        if (e.altKey && e.key === 'ArrowDown' && index + 1 < cues.length) {
          e.preventDefault();
          move(index + 1);
        }
        if (e.altKey && e.key === 'ArrowUp' && index > 0) {
          e.preventDefault();
          move(index - 1);
        }
        if (e.altKey && e.key === 'Enter') {
          e.preventDefault();
          step();
        }
        if (e.altKey && playing && !cue.locked && ['i', 'o'].includes(e.key)) {
          e.preventDefault();
          patch({ [e.key === 'i' ? 'start' : 'end']: now });
        }
      }}
    >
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
                { id: uid(), start, end: start + 2500, text: '' },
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
        <button disabled={!history.length} onClick={() => undo()}>
          <Undo2 />
          {t('studio.undo')}
        </button>
        <button disabled={!future.length} onClick={() => undo(true)}>
          <Redo2 />
          {t('studio.redo')}
        </button>
        <button
          disabled={cue.locked}
          onClick={() =>
            insert([cue, { ...cue, id: uid(), from: undefined, accepted: false }], 1, 1)
          }
        >
          <Copy />
          {t('studio.duplicate')}
        </button>
        <button
          disabled={cue.locked}
          onClick={() => {
            const parts = splitLine(
              cue,
              input.current?.selectionStart || Math.floor(dialogue(cue.text).length / 2),
              playing ? now : 0
            );
            if (parts) insert(parts, 1, 1);
            else setError(t('studio.cannotSplit'));
          }}
        >
          <Scissors />
          {t('studio.split')}
        </button>
        <button
          disabled={cue.locked || !cues[index + 1] || cues[index + 1].locked}
          onClick={() => {
            const next = cues[index + 1];
            if (
              (/[{}]/.test(next.text) || next.meta || cue.row !== undefined) &&
              !confirm(t('studio.joinHint'))
            )
              return;
            insert(
              [
                {
                  ...cue,
                  start: Math.min(cue.start, next.start),
                  end: Math.max(cue.end, next.end),
                  text: cue.text + '\n' + visible(next.text),
                  accepted: false,
                },
              ],
              2,
              0
            );
          }}
        >
          <Combine />
          {t('studio.join')}
        </button>
        <button
          disabled={cue.locked || cues.length === 1}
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
          projectId={id}
          lang={track.lang}
          glossary={book.glossary}
          index={index}
          cues={cues}
          audio={player.audio}
          close={() => setAssistant(false)}
          apply={draft => {
            if (draft.newLang) {
              const next = addTrack(
                book,
                { ...doc, cues: draft.rows },
                draft.newLang,
                !draft.replace,
                draft.model,
                draft.review
              );
              commit(change(next, { index: draft.focus }));
            } else
              edit(
                draft.rows.map((c, i) =>
                  cues[i]?.locked ? cues[i] : draft.review.includes(i) ? { ...c, review: true } : c
                ),
                draft.focus
              );
            resetView(draft.focus);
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
                update({ format: e.target.value as 'ass' | 'srt' });
              }}
            >
              <option value="ass">ASS</option>
              <option value="srt">SRT</option>
            </select>
            <button aria-expanded={source} onClick={() => setSource(!source)}>
              {t('studio.fileSource')}
            </button>
            {project.video && (
              <ServerExport
                key={JSON.stringify([track.id, track.lang, format, track.role])}
                video={project.video}
                track={track}
              />
            )}
            {book.tracks.length > 1 && <button onClick={archive}>{t('studio.archive')}</button>}
            <button className="primary" onClick={download}>
              <Download />
              {t('studio.export')}
            </button>
          </div>
        </div>
        <div className="st-track st-row">
          <select
            aria-label={t('studio.track')}
            value={book.active}
            onChange={e => switchTo(Number(e.target.value))}
          >
            {book.tracks.map((tr, i) => (
              <option key={tr.id} value={i}>
                {label(tr, i)}
              </option>
            ))}
          </select>
          <input
            aria-label={t('studio.language')}
            placeholder="de-AT"
            value={track.lang}
            maxLength={63}
            list="studio-languages"
            aria-invalid={!!track.lang && !isTag(track.lang)}
            onChange={e =>
              update({ direction: 'auto', lang: e.target.value.replace(/[^A-Za-z0-9-]/g, '') })
            }
          />
          <datalist id="studio-languages">
            {languages.map(l => (
              <option key={l.code} value={l.code}>
                {l.name}
              </option>
            ))}
          </datalist>
          {track.lang && !isTag(track.lang) && <small role="alert">{t('studio.invalidTag')}</small>}
          <select
            aria-label={t('studio.direction')}
            value={track.direction ?? 'auto'}
            onChange={e => update({ direction: e.target.value as Direction })}
          >
            <option value="auto">{t('studio.autoDir')}</option>
            <option value="rtl">{t('studio.rtl')}</option>
            <option value="ltr">{t('studio.ltr')}</option>
          </select>
          <select
            aria-label={t('studio.role')}
            value={track.role}
            onChange={e => update({ role: e.target.value as Track['role'] })}
          >
            {roles.map(r => (
              <option key={r} value={r}>
                {t(`studio.${r}`)}
              </option>
            ))}
          </select>
          <button
            onClick={() => {
              commit(addTrack(book, doc, track.lang, true));
              resetView(0);
            }}
          >
            {t('studio.clone')}
          </button>
          <button
            onClick={() => {
              commit(
                addTrack(
                  book,
                  { ...doc, cues: [{ start: cue.start, end: cue.end, text: '' }] },
                  '',
                  false
                )
              );
              resetView(0);
            }}
          >
            {t('studio.blank')}
          </button>
          <button
            disabled={book.tracks.length === 1}
            onClick={() => {
              if (!confirm(t('studio.removeTrack'))) return;
              const tracks = book.tracks.filter(tr => tr.id !== track.id);
              commit({ ...book, tracks, active: 0 });
              resetView(tracks[0].index);
            }}
          >
            {t('studio.removeTrack')}
          </button>
          <button aria-pressed={focus} onClick={() => setFocus(!focus)}>
            {t('studio.focus')}
          </button>
        </div>
        <p className="st-hint" role="status">
          {t(`studio.${state}`)} {saved && t('studio.saved')}
        </p>
        {(state === 'conflict' || state === 'storeFailed') && (
          <button onClick={fork}>{t('studio.fork')}</button>
        )}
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
        <Delivery
          video={project.video}
          audio={player.audio}
          key={track.id + '-' + cues.length}
          track={track}
          parent={parent}
          issues={problems.filter(p => p.length).length}
          now={now}
          loaded={playing}
          edit={edit}
          update={update}
          move={move}
        />
        <div className="st-editor">
          <div className="st-box">
            <div className="st-stage">
              <div
                className="st-screen"
                style={{ aspectRatio: playing && aspect ? aspect : layout.w / layout.h }}
              >
                {player.screen}
                {format === 'srt' && (
                  <div dir={dir} className="st-sub">
                    {active}
                  </div>
                )}
              </div>
              {format === 'ass' && (
                <PositionLayer
                  dir={dir}
                  key={index}
                  geometry={layout}
                  cues={cues}
                  index={index}
                  ms={playing ? now : cue.start}
                  editing={positioning && !cue.locked}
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
            <div className="st-row">
              <button
                aria-pressed={!!cue.locked}
                onClick={() => patch({ locked: !cue.locked, accepted: cue.accepted })}
              >
                {cue.locked ? <Lock /> : <Unlock />}
                {t(cue.locked ? 'studio.unlock' : 'studio.lock')}
              </button>
              <button
                disabled={cue.locked}
                onClick={() =>
                  patch({
                    accepted: !cue.accepted,
                    review: false,
                    baseline: parent?.doc.cues.find(x => x.id === cue.from)?.text ?? cue.baseline,
                  })
                }
              >
                {t(cue.accepted ? 'studio.reopen' : 'studio.accept')}
              </button>
              <button disabled={!problems.some(x => x.length)} onClick={step}>
                {t('studio.checkNext')}
              </button>
            </div>
            {problems[index].length > 0 && (
              <p className="st-alert">{problems[index].map(x => t(`studio.${x}`)).join(' · ')}</p>
            )}
            {book.tracks.length > 1 && (
              <div className="st-ref">
                <select
                  aria-label={t('studio.compare')}
                  value={refTrack?.id ?? ''}
                  onChange={e => setCompare(e.target.value)}
                >
                  <option value="">{t('studio.compare')}</option>
                  {book.tracks.map(
                    (x, i) =>
                      x.id !== track.id && (
                        <option key={x.id} value={x.id}>
                          {label(x, i)}
                        </option>
                      )
                  )}
                </select>
                {refLine && (
                  <>
                    <p dir={direction(refTrack?.lang ?? '', refTrack?.direction)}>
                      {visible(refLine.text)}
                    </p>
                    <div className="st-row">
                      <button
                        disabled={cue.locked}
                        onClick={() => patch({ start: refLine.start, end: refLine.end })}
                      >
                        {t('studio.alignCue')}
                      </button>
                      {format === 'ass' && /\\[kK]/.test(refLine.text) && (
                        <button
                          disabled={cue.locked}
                          onClick={() => {
                            try {
                              patch({ text: transferKaraoke(refLine, cue), positioned: true });
                            } catch {
                              setError(t('studio.kMismatch'));
                            }
                          }}
                        >
                          {t('studio.copyK')}
                        </button>
                      )}
                    </div>
                  </>
                )}
              </div>
            )}
            <div className="st-times">
              {(['start', 'end'] as const).map(field => (
                <label key={field}>
                  {t(field === 'start' ? 'studio.start' : 'studio.end')} · ms
                  <input
                    disabled={cue.locked}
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
              ref={input}
              lang={track.lang || undefined}
              spellCheck={true}
              dir={dir}
              disabled={cue.locked}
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
                  disabled={cue.locked}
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
                  : Math.round((countText(visible(cue.text)) * 1000) / (cue.end - cue.start)) +
                    ' ' +
                    t('studio.cps')}
              </small>
            </div>
            <small>{t('studio.plain')}</small>
            {format === 'ass' && (
              <Design
                key={track.id + '-' + cue.id}
                cue={cue}
                doc={doc}
                patch={patch}
                update={update}
                project={project}
              />
            )}
            <details>
              <summary>{t('studio.context')}</summary>
              {[index - 1, index + 1].map(
                i =>
                  cues[i] && (
                    <button key={i} onClick={() => move(i)}>
                      {i + 1} · <bdi dir={dir}>{visible(cues[i].text)}</bdi>
                    </button>
                  )
              )}
            </details>
            <details>
              <summary>{t('studio.glossary')}</summary>
              <textarea
                value={book.glossary}
                placeholder="Senpai = Senpai"
                onChange={e => commit({ ...book, glossary: e.target.value })}
              />
            </details>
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
          <details>
            <summary>{t('studio.batch')}</summary>
            <div className="st-row">
              <input
                placeholder={t('studio.find')}
                value={search}
                onChange={e => {
                  find(e.target.value);
                  exclude([]);
                }}
              />
              <input
                placeholder={t('studio.replace')}
                value={replacement}
                onChange={e => replace(e.target.value)}
              />
              <button
                disabled={!search || /[{}]/.test(replacement)}
                onClick={() => {
                  edit(replaceInTrack(track, search, replacement, excluded));
                  find('');
                  exclude([]);
                }}
              >
                {t('studio.applyDraft')}
              </button>
              <input
                type="number"
                aria-label={t('studio.shift')}
                value={shift}
                onChange={e => offset(Number(e.target.value))}
              />
              <button
                disabled={
                  !Number.isInteger(shift) ||
                  !shift ||
                  cues.some(c => !c.locked && c.start + shift < 0)
                }
                onClick={() => {
                  edit(
                    cues.map(c =>
                      c.locked ? c : { ...c, start: c.start + shift, end: c.end + shift }
                    )
                  );
                  offset(0);
                }}
              >
                {t('studio.shift')}
              </button>
            </div>
            {search && (
              <div className="st-scroll">
                {replaceInTrack(track, search, replacement, []).map(
                  (c, i) =>
                    c !== cues[i] && (
                      <label key={i}>
                        <input
                          type="checkbox"
                          checked={!excluded.includes(i)}
                          onChange={e =>
                            exclude(
                              e.target.checked ? excluded.filter(x => x !== i) : [...excluded, i]
                            )
                          }
                        />
                        {i + 1} · <bdi dir={dir}>{visible(cues[i].text)}</bdi> → {visible(c.text)}
                      </label>
                    )
                )}
              </div>
            )}
          </details>
          <details>
            <summary>{t('studio.shortcuts')}</summary>
            <p>{t('studio.keys')}</p>
          </details>
          <div className="st-list" key={current}>
            {filtered.slice(current * 50, current * 50 + 50).map(({ c, i }) => (
              <button
                key={i}
                disabled={busy}
                className={index === i ? 'selected' : ''}
                onClick={() => move(i)}
              >
                <b>
                  {i + 1}
                  {c.locked ? ' 🔒' : problems[i].length ? ' ⚠' : ''}
                </b>
                <small>{time(c.start)}</small>
                <span dir={dir}>{visible(c.text) || '…'}</span>
              </button>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
