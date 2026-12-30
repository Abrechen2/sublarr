import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { visible, type Cue } from './document';
import { replaceInTrack, type Track } from './workspace';

type Props = {
  track: Track;
  dir: string;
  edit: (next: Cue[]) => void;
};

export function BatchTools({ track, dir, edit }: Props) {
  const { t } = useTranslation('common');
  const cues = track.doc.cues;
  const [search, find] = useState('');
  const [replacement, replace] = useState('');
  const [excluded, exclude] = useState<number[]>([]);
  const [shift, offset] = useState(0);

  return (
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
            !Number.isInteger(shift) || !shift || cues.some(c => !c.locked && c.start + shift < 0)
          }
          onClick={() => {
            edit(
              cues.map(c => (c.locked ? c : { ...c, start: c.start + shift, end: c.end + shift }))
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
                      exclude(e.target.checked ? excluded.filter(x => x !== i) : [...excluded, i])
                    }
                  />
                  {i + 1} · <bdi dir={dir}>{visible(cues[i].text)}</bdi> → {visible(c.text)}
                </label>
              )
          )}
        </div>
      )}
    </details>
  );
}
