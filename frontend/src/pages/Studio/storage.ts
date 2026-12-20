import type { Snapshot } from './workspace';
export class Conflict extends Error {}
let connection: Promise<IDBDatabase> | undefined;
function db() {
  if (!connection)
    connection = new Promise((resolve, reject) => {
      const request = indexedDB.open('sublarr-studio', 1);
      request.onupgradeneeded = () => {
        request.result.createObjectStore('projects', { keyPath: 'id' });
        request.result.createObjectStore('jobs');
      };
      request.onerror = () => reject(request.error);
      request.onsuccess = () => resolve(request.result);
    });
  return connection;
}
async function request<T>(
  store: string,
  fn: (s: IDBObjectStore) => IDBRequest<T>,
  write = false
): Promise<T> {
  const tx = (await db()).transaction(store, write ? 'readwrite' : 'readonly');
  return new Promise((resolve, reject) => {
    const r = fn(tx.objectStore(store));
    tx.oncomplete = () => resolve(r.result);
    tx.onabort = () => reject(tx.error);
  });
}
export async function projects(): Promise<Snapshot[]> {
  const all = await request<Snapshot[]>('projects', s => s.getAll());
  return all.sort((a, b) => b.time - a.time);
}
export async function save(snap: Snapshot, remove = false) {
  const tx = (await db()).transaction(['projects', 'jobs'], 'readwrite');
  return new Promise<number>((resolve, reject) => {
    const store = tx.objectStore('projects');
    const read = store.get(snap.id);
    read.onsuccess = () => {
      if ((read.result?.revision ?? 0) !== snap.revision) {
        reject(new Conflict());
        tx.abort();
        return;
      }
      if (remove) {
        store.delete(snap.id);
        tx.objectStore('jobs').delete(snap.id);
      } else store.put({ ...snap, revision: snap.revision + 1 });
    };
    tx.oncomplete = () => resolve(snap.revision + 1);
    tx.onabort = () => reject(tx.error);
  });
}
export type Cache = { key: string; parts: Record<string, unknown> };
export const loadJob = (id: string) => request<Cache | undefined>('jobs', s => s.get(id));
export const saveJob = (id: string, value: Cache) => request('jobs', s => s.put(value, id), true);

// Compare every revision in one transaction. A conflict cancels the entire batch.
export async function saveBatch(items: Snapshot[]) {
  const tx = (await db()).transaction('projects', 'readwrite');
  return new Promise<void>((resolve, reject) => {
    const store = tx.objectStore('projects');
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(tx.error ?? new Conflict());
    for (const item of items) {
      const read = store.get(item.id);
      read.onsuccess = () => {
        if (read.result?.revision !== item.revision) {
          tx.abort();
          return;
        }
        store.put({ ...item, revision: item.revision + 1 });
      };
    }
  });
}
