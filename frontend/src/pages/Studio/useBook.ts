import { useEffect, useRef, useState } from 'react';
import { change, current, initial, uid, type Book, type Snapshot, type Track } from './workspace';
import { save, Conflict } from './storage';
import type { Project } from './index';
import type { Cue } from './document';

export function useBook(project: Project, resume?: Snapshot) {
  const [book, setBook] = useState<Book>(() => resume?.book ?? initial(project));
  const [history, past] = useState<Book[]>([]);
  const [future, ahead] = useState<Book[]>([]);
  const [query, setQuery] = useState(resume?.query ?? '');
  const [state, status] = useState<'stored' | 'writing' | 'conflict' | 'storeFailed'>('writing');
  const [id, setId] = useState(() => resume?.id ?? uid());
  const version = useRef(resume?.revision ?? 0);
  const chain = useRef(Promise.resolve());
  const pending = useRef(0);
  const clockRef = useRef({ at: resume?.at ?? 0, audio: resume?.audio ?? 0 });
  const track = current(book);
  const { index, format, doc } = track;
  const { cues } = doc;
  const [page, setPage] = useState(Math.floor(index / 50));
  function commit(next: Book) {
    past(h => [...h.slice(-39), book]);
    ahead([]);
    setBook(next);
  }
  function update(props: Partial<Track>) {
    commit(change(book, props));
  }
  function edit(next: Cue[], target = index) {
    update({ doc: { ...doc, cues: next }, index: target });
  }
  function setIndex(i: number) {
    setBook(change(book, { index: i }));
  }
  function travel(redo = false) {
    const next = (redo ? future : history).at(-1);
    if (!next) return;
    if (redo) {
      ahead(future.slice(0, -1));
      past([...history, book]);
    } else {
      past(history.slice(0, -1));
      ahead([...future, book]);
    }
    setBook(next);
    setPage(Math.floor(current(next).index / 50));
    setQuery('');
    return current(next);
  }
  function fork() {
    version.current = 0;
    setId(uid());
  }
  useEffect(() => {
    const token = ++pending.current;
    const ref = version;
    status('writing');
    chain.current = chain.current.then(async () => {
      if (token !== pending.current) return;
      try {
        const rev = await save({
          id,
          revision: ref.current,
          project,
          book,
          query,
          ...clockRef.current,
          time: Date.now(),
        });
        ref.current = rev;
        if (token === pending.current) status('stored');
      } catch (e) {
        if (token === pending.current) status(e instanceof Conflict ? 'conflict' : 'storeFailed');
      }
    });
  }, [book, id, query, project]);
  return {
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
  };
}
