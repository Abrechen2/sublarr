import { ScanSearch } from 'lucide-react';
import { Report, ModelReview, useEvidence } from './AnalysisPanel';
import { useAnalysis } from './useAnalysis';
import { StudioWave } from './StudioWave';
import { DraftActions, StudioMedia } from './ProjectTools';
import { getSubtitleContent } from '@/api/system/tools';
import { initial } from './workspace';
import { TrackBar } from './TrackBar';
import { CueList } from './CueList';
import { Delivery } from './Delivery';
import { countText, direction } from './language';
import { transferKaraoke } from './effects';
import { ServerExport } from './ServerExport';
import { useMemo, useEffect, useState, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Languages,
  ArrowLeft,
  Mic,
  Wrench,
  Zap,
  Layers,
  CircleHelp,
  X,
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
} from 'lucide-react';
import { useBook } from './useBook';
import { change, addTrack, splitLine, uid, type Snapshot, type Track } from './workspace';
import { Design } from './Design';
import { Assistant } from './Assistant';
import { useStudioAudio } from './useStudioAudio';
import { usePlayback } from './usePlayback';
import type { Project } from './index';
import {
  readDoc,
  dialogue,
  editDialogue,
  invalid,
  serialize,
  time,
  visible,
  type Cue,
} from './document';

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
  const input = useRef<HTMLTextAreaElement>(null);
  const dir = direction(track.lang, track.direction);
  const parent = book.tracks.find(tr => tr.id === track.parent);
  const dirty = state !== 'stored';
  const [saved, setSaved] = useState(false);
  useEffect(() => setSaved(false), [book]);
  const [error, setError] = useState('');
  const cue = cues[index];
  const layout = useMemo(() => geometry(doc.ass), [doc.ass]);
  const { audioLabels, tags } = useStudioAudio(
    project,
    !project.audio.length || !project.audioLanguages?.length
  );
  const player = usePlayback({ ...project, audio: audioLabels }, cue, resume?.audio, resume?.at);
  const { loaded: playing, now, busy, aspect } = player;
  useEffect(() => {
    clockRef.current = { at: playing ? now : cue.start, audio: player.audio };
  }, [clockRef, playing, now, player.audio, cue.start]);
  const [assistant, setAssistant] = useState<false | 'speech' | 'translate'>(false);
  const [tool, setTool] = useState<
    'analysis' | 'tracks' | 'repair' | 'auto' | 'export' | 'help' | undefined
  >(project.timing ? 'repair' : undefined);
  function toggleTool(next: typeof tool) {
    setTool(tool === next ? undefined : next);
    setSource(false);
  }
  const latestBook = useRef(book);
  latestBook.current = book;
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
  function move(i: number, seek = true) {
    showIssues(false);
    setIndex(i);
    setError('');
    setQuery('');
    setPage(Math.floor(i / 50));
    if (seek && (playing || busy)) void player.seek(cues[i].start);
  }
  function resetView(i: number) {
    showIssues(false);
    setQuery('');
    setPage(Math.floor(i / 50));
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
  const refTrack = book.tracks.find(x => x.id === compare && x !== track) ?? parent;
  const { evidence, speech, scenes } = useEvidence(project.video, player.audio);
  const { problems, report } = useAnalysis(track, parent, refTrack, evidence);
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
      className={'studio editing st-workspace' + (focus ? ' st-focus' : '')}
      onKeyDown={e => {
        if (e.key === 'Escape' && !assistant) toggleTool(undefined);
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
      {assistant && (
        <Assistant
          initialSpeech={assistant === 'speech'}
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
            <button
              onClick={() => {
                if (!dirty || confirm(t('studio.discard'))) close();
              }}
            >
              <ArrowLeft />
              {t('studio.library')}
            </button>

            <button aria-pressed={focus} onClick={() => setFocus(!focus)}>
              {t('studio.focus')}
            </button>
            <button
              className="primary"
              aria-expanded={tool === 'export'}
              onClick={() => toggleTool('export')}
            >
              <Download />
              {t('studio.outputMenu')}
            </button>
          </div>
        </div>
        <div className="st-projectbar st-row" role="group" aria-label={t('studio.projectHelp')}>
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
          <button
            disabled={busy}
            onClick={() => {
              if (!project.video) {
                setError(t('studio.needAudio'));
                return;
              }
              player.pause();
              setError('');
              setAssistant('speech');
            }}
          >
            <Mic />
            {t('studio.transcribe')}
          </button>
          <button
            disabled={busy}
            onClick={() => {
              player.pause();
              setError('');
              setAssistant('translate');
            }}
          >
            <Languages />
            {t('studio.translate')}
          </button>
          {(
            [
              ['tracks', Layers],
              ['repair', Wrench],
              ['auto', Zap],
              ['analysis', ScanSearch],
            ] as const
          ).map(([name, Icon]) => (
            <button key={name} aria-expanded={tool === name} onClick={() => toggleTool(name)}>
              <Icon />
              {t(`studio.tool_${name}`)}
            </button>
          ))}
          <button
            aria-label={t('studio.projectHelp')}
            title={t('studio.projectHelp')}
            aria-expanded={tool === 'help'}
            onClick={() => toggleTool('help')}
          >
            <CircleHelp />
          </button>
        </div>
        {tool && (
          <div className="st-head st-panel-title">
            <h2>
              {t(`studio.tool_${tool}`)} · {project.name} · {label(track, book.active)}
            </h2>
            <button aria-label={t('studio.close')} onClick={() => toggleTool(undefined)}>
              <X />
            </button>
          </div>
        )}
        {tool === 'export' && report.notices.length > 0 && (
          <div className="st-row">
            <button className="st-alert" onClick={() => setTool('analysis')}>
              {t('studio.findings')} · {report.notices.length} → {t('studio.tool_analysis')}
            </button>
          </div>
        )}
        {tool === 'analysis' && (
          <section className="st-box">
            <div className="st-row">
              {book.tracks.length > 1 && (
                <select
                  aria-label={t('studio.compare')}
                  value={refTrack?.id ?? ''}
                  onChange={e => setCompare(e.target.value)}
                >
                  <option value="">{t('studio.compare')}</option>
                  {book.tracks.map(
                    (tr, i) =>
                      tr !== track && (
                        <option key={tr.id} value={tr.id}>
                          {label(tr, i)}
                        </option>
                      )
                  )}
                </select>
              )}
              {project.video && (
                <>
                  {(
                    [
                      ['speechScan', speech],
                      ['sceneScan', scenes],
                    ] as const
                  ).map(([name, q]) => (
                    <button
                      key={name}
                      disabled={scenes.isFetching || speech.isFetching}
                      onClick={() => void q.refetch()}
                    >
                      {t(`studio.${name}`)} ·{' '}
                      {q.isFetching
                        ? '…'
                        : q.isError
                          ? t('studio.scanFailed')
                          : !q.data
                            ? t('studio.startScan')
                            : !q.data.available
                              ? t('studio.scanUnavailable')
                              : 'segments' in q.data
                                ? q.data.segments.length
                                : q.data.scenes.length}
                    </button>
                  ))}
                  <small>{t('studio.scanHint')}</small>
                </>
              )}
            </div>
            <Report
              report={report}
              addGap={n => {
                const origin =
                  n.sourceIndex === undefined ? undefined : refTrack?.doc.cues[n.sourceIndex];
                const idx = cues.findIndex(c => c.start > n.start);
                const pos = idx < 0 ? cues.length : idx;
                const linked = track.parent === refTrack?.id ? origin : undefined;
                const row = {
                  id: uid(),
                  start: n.start,
                  end: n.end,
                  text: '',
                  review: true,
                  from: linked?.id,
                  baseline: linked?.text,
                };
                edit([...cues.slice(0, pos), row, ...cues.slice(pos)], pos);
                resetView(pos);
                if (project.video) void player.seek(n.start, false);
              }}
              jump={n => {
                if (n.index !== undefined) move(n.index);
                else {
                  const i = cues.findIndex(c => c.start >= n.start);
                  move(i < 0 ? cues.length - 1 : i, false);
                }
                if (project.video && (!(playing || busy) || n.index === undefined))
                  void player.seek(n.start, false);
              }}
            />
            {refTrack && (
              <ModelReview
                source={refTrack}
                track={track}
                i={index}
                apply={text => patch({ text, review: true })}
              />
            )}
          </section>
        )}
        <div hidden={tool !== 'export'} className="st-export">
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
        {tool === 'tracks' && (
          <div className="st-box">
            <TrackBar book={book} cue={cue} update={update} commit={commit} resetView={resetView} />

            <StudioMedia
              project={project}
              importFile={async path => {
                try {
                  const imported = readDoc((await getSubtitleContent(path)).content);
                  if (latestBook.current !== book) {
                    setError(t('studio.retryImport'));
                    return;
                  }
                  if (!imported.cues.length) throw new Error('Empty subtitles');
                  const meta = initial({
                    ...project,
                    name: path.split(/[\\/]/).pop() || path,
                    doc: imported,
                    startIndex: 0,
                  }).tracks[0];
                  commit({ ...book, tracks: [...book.tracks, meta], active: book.tracks.length });
                  resetView(0);
                } catch {
                  setError(t('studio.failed'));
                }
              }}
            />
          </div>
        )}
        {tool === 'auto' && <DraftActions key={track.id} cues={cues} apply={rows => edit(rows)} />}
        {tool === 'help' && <div className="st-box">{t('studio.projectInfo')}</div>}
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
          panel={tool}
          video={project.video}
          audio={player.audio}
          audioLabel={audioLabels[player.audio]}
          audioLanguage={tags?.[player.audio] ?? project.audioLanguages?.[player.audio]}
          pause={player.pause}
          key={track.id + '-' + cues.length}
          track={track}
          parent={parent}
          issues={report.notices.length}
          now={now}
          loaded={playing}
          edit={edit}
          update={update}
          move={move}
        />
        <div className="st-editor">
          <div className="st-box st-video">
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
          <CueList
            key={track.id}
            track={track}
            problems={problems}
            query={query}
            setQuery={setQuery}
            page={page}
            setPage={setPage}
            move={move}
            index={index}
            dir={dir}
            busy={busy}
            issuesOnly={issuesOnly}
            edit={edit}
          />
          {player.waveform && (
            <StudioWave
              evidence={evidence}
              uncovered={report.uncovered}
              cues={cues}
              active={index}
              from={player.from}
              duration={player.duration}
              ass={format === 'ass'}
              now={now}
              running={player.running}
              busy={busy}
              pause={player.pause}
              waveform={player.waveform}
              select={move}
              commit={(start, end) => patch({ start, end })}
            />
          )}
          <div className="st-box st-current">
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
            <div className={'st-bilingual' + (book.tracks.length === 1 ? ' st-single' : '')}>
              <div>
                {' '}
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
              </div>
              <div>
                {' '}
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
                            format === 'ass'
                              ? e.target.value.replace(/\\N/g, '\n')
                              : e.target.value,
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
              </div>
            </div>
            <div className="st-row st-line-tools">
              {' '}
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
            </div>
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
                placeholder={t('studio.termExample')}
                onChange={e => commit({ ...book, glossary: e.target.value })}
              />
            </details>
          </div>
        </div>
      </section>
    </div>
  );
}
