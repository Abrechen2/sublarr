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
import { direction } from './language';
import { CurrentCue } from './CurrentCue';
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
} from 'lucide-react';
import { useBook } from './useBook';
import { change, addTrack, uid, type Snapshot, type Track } from './workspace';
import { Assistant } from './Assistant';
import { useStudioAudio } from './useStudioAudio';
import { usePlayback } from './usePlayback';
import type { Project } from './index';
import { readDoc, invalid, serialize, visible, type Cue } from './document';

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
  const bookState = useBook(project, resume);
  const {
    book,
    setBook,
    commit,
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
  } = bookState;
  const [issuesOnly, showIssues] = useState(false);
  const [focus, setFocus] = useState(false);
  const [compare, setCompare] = useState('');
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
  function step() {
    const next = problems.findIndex((p, i) => i > index && p.length);
    const target = next < 0 ? problems.findIndex(p => p.length) : next;
    if (target >= 0) move(target);
  }
  const refTrack = book.tracks.find(x => x.id === compare && x !== track) ?? parent;
  const { evidence, speech, scenes } = useEvidence(project.video, player.audio);
  const { problems, report } = useAnalysis(track, parent, refTrack, evidence);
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
          <CurrentCue
            project={project}
            bookState={bookState}
            player={player}
            parent={parent}
            refTrack={refTrack}
            setCompare={setCompare}
            label={label}
            dir={dir}
            problems={problems}
            patch={patch}
            move={move}
            step={step}
            resetView={resetView}
            undo={undo}
            setError={setError}
          />
        </div>
      </section>
    </div>
  );
}
