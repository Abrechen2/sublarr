import { useTranslation } from 'react-i18next';
import { useSupportedLanguages } from '@/hooks/system/core';
import { isTag, type Direction } from './language';
import { addTrack, roles, type Track, type Book } from './workspace';
import type { Cue } from './document';
type Props = {
  book: Book;
  cue: Cue;
  switchTo: (index: number) => void;
  update: (patch: Partial<Track>) => void;
  label: (track: Track, index: number) => string;
  commit: (next: Book) => void;
  resetView: (index: number) => void;
  focus: boolean;
  setFocus: (next: boolean) => void;
};
export function TrackBar({
  book,
  cue,
  switchTo,
  update,
  label,
  commit,
  resetView,
  focus,
  setFocus,
}: Props) {
  const { t } = useTranslation('common');
  const { data: languages = [] } = useSupportedLanguages();
  const track = book.tracks[book.active];
  const doc = track.doc;
  return (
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
        placeholder={t('studio.languageExample')}
        value={track.lang}
        maxLength={63}
        list="studio-languages"
        aria-invalid={!!track.lang && !isTag(track.lang)}
        onChange={e => update({ direction: 'auto', lang: e.target.value.replace(/[^A-Za-z0-9-]/g, '') })}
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
            addTrack(book, { ...doc, cues: [{ start: cue.start, end: cue.end, text: '' }] }, '', false)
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
  );
}
