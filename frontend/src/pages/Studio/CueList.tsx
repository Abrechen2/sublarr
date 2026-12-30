import { useTranslation } from 'react-i18next';
import { useMemo } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { dialogue, visible, time, type Cue } from './document';
import type { Track } from './workspace';
import { BatchTools } from './BatchTools';

type Props = {
  track: Track;
  problems: string[][];
  query: string;
  setQuery: (text: string) => void;
  page: number;
  setPage: (page: number) => void;
  move: (index: number) => void;
  index: number;
  dir: string;
  busy: boolean;
  issuesOnly: boolean;
  edit: (next: Cue[]) => void;
};
export function CueList({
  track,
  problems,
  query,
  setQuery,
  page,
  setPage,
  move,
  index,
  dir,
  busy,
  issuesOnly,
  edit,
}: Props) {
  const { t } = useTranslation('common');
  const cues = track.doc.cues;
  const filtered = useMemo(
    () =>
      cues
        .map((c, i) => ({ c, i }))
        .filter(
          ({ c, i }) =>
            (!issuesOnly || problems[i].length) &&
            dialogue(c.text).toLowerCase().includes(query.toLowerCase())
        ),
    [cues, issuesOnly, problems, query]
  );
  const pages = Math.max(1, Math.ceil(filtered.length / 50));
  const current = Math.min(page, pages - 1);

  return (
    <div className="st-box st-cues">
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
      <BatchTools track={track} dir={dir} edit={edit} />
      <details>
        <summary>{t('studio.shortcuts')}</summary>
        <details>
          <summary>{t('studio.roleDetails')}</summary>
          <p>{t('studio.keys')}</p>
        </details>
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
  );
}
