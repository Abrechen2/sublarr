import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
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
import { Design } from './Design';
import { dialogue, editDialogue, invalid, time, visible, type Cue } from './document';
import { transferKaraoke } from './effects';
import type { Project } from './index';
import { countText, direction } from './language';
import type { useBook } from './useBook';
import type { usePlayback } from './usePlayback';
import { splitLine, uid, type Track } from './workspace';

type Props = {
  project: Project;
  bookState: Pick<
    ReturnType<typeof useBook>,
    'book' | 'track' | 'edit' | 'update' | 'commit' | 'history' | 'future' | 'setPage' | 'setQuery'
  >;
  player: Pick<ReturnType<typeof usePlayback>, 'loaded' | 'busy' | 'now' | 'seek'>;
  parent?: Track;
  refTrack?: Track;
  setCompare: (id: string) => void;
  label: (track: Track, index: number) => string;
  dir: string;
  problems: string[][];
  patch: (changes: Partial<Cue>) => void;
  move: (index: number) => void;
  step: () => void;
  resetView: (index: number) => void;
  undo: (redo?: boolean) => void;
  setError: (message: string) => void;
};

export function CurrentCue({
  project,
  bookState,
  player,
  parent,
  refTrack,
  setCompare,
  label,
  dir,
  problems,
  patch,
  move,
  step,
  resetView,
  undo,
  setError,
}: Props) {
  const { t } = useTranslation('common');
  const { book, track, edit, update, commit, history, future, setPage, setQuery } = bookState;
  const { doc, format, index } = track;
  const { cues } = doc;
  const cue = cues[index];
  const { loaded: playing, busy, now } = player;
  const input = useRef<HTMLTextAreaElement>(null);
  const [raw, setRaw] = useState(false);
  const refLine =
    refTrack?.doc.cues.find(c => c.id === cue.from || c.from === cue.id) ??
    refTrack?.doc.cues.find(c => c.start <= cue.start && c.end > cue.start);

  function insert(items: Cue[], count: number, focus: number) {
    const target = index + focus;
    edit([...cues.slice(0, index), ...items, ...cues.slice(index + count)], target);
    resetView(target);
    if (playing) void player.seek(items[focus].start);
  }

  return (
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
            {playing && <button onClick={() => patch({ [field]: now })}>{t('studio.mark')}</button>}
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
                    text: format === 'ass' ? e.target.value.replace(/\\N/g, '\n') : e.target.value,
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
  );
}
