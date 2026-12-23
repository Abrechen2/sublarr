import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { replaceInTrack, type Snapshot } from './workspace';
import { saveBatch } from './storage';
import { dialogue, invalid } from './document';

export function Season({
  items,
  update,
}: {
  items: Snapshot[];
  update: (items: Snapshot[]) => void;
}) {
  const { t } = useTranslation('common');
  const [search, find] = useState('');
  const [replacement, replace] = useState('');
  const [selected, select] = useState<string[]>([]);
  const [back, remember] = useState<Snapshot[]>([]);
  const [message, setMessage] = useState('');
  const [busy, wait] = useState(false);
  const matches = useMemo(
    () =>
      !search
        ? []
        : items.flatMap(item =>
            item.book.tracks.flatMap(tr =>
              replaceInTrack(tr, search, replacement, []).flatMap((cue, i) => {
                const old = tr.doc.cues[i];
                return old === cue
                  ? []
                  : [{ key: [item.id, tr.id, i].join('/'), item, tr, i, cue, old }];
              })
            )
          ),
    [items, search, replacement]
  );
  async function apply(undo: boolean) {
    if (!confirm(t('studio.seasonConfirm'))) return;
    const changes = new Map(matches.filter(m => selected.includes(m.key)).map(m => [m.old, m.cue]));
    const before: Snapshot[] = [];
    const next = undo
      ? back
      : items.flatMap(item => {
          let changed = false;
          const tracks = item.book.tracks.map(tr => {
            const cues = tr.doc.cues.map(c => {
              if (changes.has(c)) changed = true;
              return changes.get(c) ?? c;
            });
            return { ...tr, doc: { ...tr.doc, cues } };
          });
          if (!changed) return [];
          before.push({ ...item, revision: item.revision + 1 });
          return [{ ...item, book: { ...item.book, tracks }, time: Date.now() }];
        });
    wait(true);
    try {
      await saveBatch(next);
      const saved = new Map(next.map(s => [s.id, { ...s, revision: s.revision + 1 }]));
      update(items.map(s => saved.get(s.id) ?? s));
      select([]);
      remember(before);
      setMessage(t('studio.stored'));
    } catch {
      setMessage(t('studio.storageError'));
    } finally {
      wait(false);
    }
  }
  return (
    <details>
      <summary>{t('studio.season')}</summary>
      <p>{t('studio.localOnly')}</p>
      <div className="st-row">
        <input
          aria-label={t('studio.seasonSearch')}
          placeholder={t('studio.seasonSearch')}
          value={search}
          onChange={e => {
            find(e.target.value);
            select([]);
          }}
        />
        <input
          aria-label={t('studio.seasonReplace')}
          placeholder={t('studio.seasonReplace')}
          value={replacement}
          onChange={e => {
            replace(e.target.value);
            select([]);
          }}
        />
        <button disabled={busy || !selected.length} onClick={() => apply(false)}>
          {t('studio.seasonApply')} ({selected.length})
        </button>
        {!!back.length && (
          <button disabled={busy} onClick={() => apply(true)}>
            {t('studio.seasonUndo')}
          </button>
        )}
      </div>
      <small role="status">{message}</small>
      <div className="st-scroll">
        {matches.map(({ key, item, tr, i, cue, old }) => (
          <label key={key} className="st-row">
            <input
              type="checkbox"
              disabled={invalid(cue) || !dialogue(cue.text).trim()}
              checked={selected.includes(key)}
              onChange={e =>
                select(e.target.checked ? [...selected, key] : selected.filter(k => k !== key))
              }
            />
            {item.project.name} · {tr.lang} · {tr.role} · #{i + 1}
            <del dir="auto">{dialogue(old.text)}</del> → <ins dir="auto">{dialogue(cue.text)}</ins>
          </label>
        ))}
      </div>
    </details>
  );
}
