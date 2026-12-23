import { strToU8, zipSync } from 'fflate';
import type { Track } from './workspace';
import { serialize } from './document';

export function pack(tracks: Track[]) {
  const files: Record<string, Uint8Array> = {};
  tracks.forEach(({ doc, lang, role, format }, i) => {
    const language = lang.replace(/[^a-zA-Z0-9-]/g, '') || 'und';
    const name = String(i + 1).padStart(2, '0') + '.' + language + '.' + role + '.' + format;
    files[name] = new Uint8Array(strToU8(serialize(doc, format)));
  });
  return zipSync(files, { level: 1 });
}
