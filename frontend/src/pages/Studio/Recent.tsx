import { Season } from './Season';
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Trash2, ArrowRight } from 'lucide-react';
import { projects, save } from './storage';
import { current, findings, type Snapshot } from './workspace';
export function Recent({ open }: { open: (s: Snapshot) => void }) {
  const { t } = useTranslation('common');
  const [items, set] = useState<Snapshot[]>([]);
  const [fail, error] = useState(false);
  const [filter, search] = useState('');
  useEffect(() => {
    projects()
      .then(set)
      .catch(() => error(true));
  }, []);
  const summaries = useMemo(
    () =>
      items.map(s => {
        const tr = current(s.book);
        const issues = findings(
          tr,
          s.book.tracks.find(x => x.id === tr.parent)
        );
        return {
          s,
          tr,
          first: issues.findIndex(x => x.length),
          count: issues.filter(x => x.length).length,
          keywords: (
            s.project.name +
            ' ' +
            s.book.tracks.map(track => track.lang).join(' ')
          ).toLowerCase(),
        };
      }),
    [items]
  );
  const term = filter.toLowerCase();
  if (fail) return <p role="alert">{t('studio.storageError')}</p>;
  if (!items.length) return null;
  return (
    <details className="st-box st-recent" open>
      <summary>
        {t('studio.recent')} · {items.length}
      </summary>
      <small>{t('studio.device')}</small>
      <Season items={items} update={set} />
      {items.length > 3 && (
        <input
          type="search"
          aria-label={t('studio.searchDraft')}
          placeholder={t('studio.searchDraft')}
          value={filter}
          onChange={e => search(e.target.value)}
        />
      )}
      <div className="st-scroll">
        {summaries
          .filter(x => x.keywords.includes(term))
          .map(({ s, tr, first, count }) => {
            return (
              <div key={s.id} className="st-row">
                <button onClick={() => open(s)}>
                  <ArrowRight />
                  {s.project.name}
                  <small>
                    {tr.lang} · {tr.index + 1}/{tr.doc.cues.length} ·{' '}
                    {new Date(s.time).toLocaleString()}
                  </small>
                </button>
                {first >= 0 && (
                  <button
                    onClick={() =>
                      open({
                        ...s,
                        query: '',
                        book: {
                          ...s.book,
                          tracks: s.book.tracks.map(x => (x === tr ? { ...tr, index: first } : x)),
                        },
                      })
                    }
                  >
                    {t('studio.issues')} · {count}
                  </button>
                )}
                <button
                  aria-label={t('studio.deleteDraft')}
                  onClick={async () => {
                    if (confirm(t('studio.deleteDraft'))) {
                      try {
                        await save(s, true);
                        set(items.filter(x => x !== s));
                      } catch {
                        error(true);
                      }
                    }
                  }}
                >
                  <Trash2 />
                </button>
              </div>
            );
          })}
      </div>
    </details>
  );
}
