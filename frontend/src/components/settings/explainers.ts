import type { DiagramState } from './TrackDiagram'

export type ExplainerTopic =
  | 'extract'
  | 'remove_extracted'
  | 'foreign_cleanup'
  | 'variants'
  | 'sdh'
  | 'audio_cleanup'

interface ExplainerDef {
  readonly before: DiagramState
  readonly after: DiagramState
}

const JA = { label: 'Audio JA', tone: 'audio' } as const
const RU = { label: 'Audio RU', tone: 'audio' } as const
const DE_AUDIO = { label: 'Audio DE', tone: 'audio' } as const

/** Picture data per topic. The words live in settings.json (explainers.<topic>). */
export const EXPLAINERS: Record<ExplainerTopic, ExplainerDef> = {
  extract: {
    before: { video: [JA, { label: 'Sub EN', tone: 'sub' }, { label: 'Sub DE', tone: 'sub' }, { label: 'Sub FR', tone: 'sub' }], files: [] },
    after: {
      video: [JA, { label: 'Sub EN', tone: 'sub' }, { label: 'Sub DE', tone: 'sub' }, { label: 'Sub FR', tone: 'sub', state: 'unused' }],
      files: [{ label: 'Episode.en.srt', tone: 'file', state: 'new' }, { label: 'Episode.de.srt', tone: 'file', state: 'new' }],
    },
  },
  remove_extracted: {
    before: {
      video: [JA, { label: 'Sub EN', tone: 'sub' }, { label: 'Sub DE', tone: 'sub' }],
      files: [{ label: 'Episode.en.srt', tone: 'file' }, { label: 'Episode.de.srt', tone: 'file' }],
    },
    after: {
      video: [JA, { label: 'Sub EN', tone: 'sub', state: 'removed' }, { label: 'Sub DE', tone: 'sub', state: 'removed' }],
      files: [
        { label: 'Episode.en.srt', tone: 'file' },
        { label: 'Episode.de.srt', tone: 'file' },
        { label: 'Video-Backup (Trash)', tone: 'backup', state: 'new' },
      ],
    },
  },
  foreign_cleanup: {
    before: { video: [JA, { label: 'Sub DE', tone: 'sub' }, { label: 'Sub FR', tone: 'sub' }, { label: 'Sub ES', tone: 'sub' }], files: [] },
    after: {
      video: [JA, { label: 'Sub DE', tone: 'sub' }, { label: 'Sub FR', tone: 'sub', state: 'removed' }, { label: 'Sub ES', tone: 'sub', state: 'removed' }],
      files: [{ label: 'Video-Backup (Trash)', tone: 'backup', state: 'new' }],
    },
  },
  variants: {
    before: {
      video: [{ label: 'DE ASS', tone: 'sub' }, { label: 'DE SRT', tone: 'sub' }, { label: 'DE Forced', tone: 'sub' }, { label: 'DE SDH', tone: 'sub' }],
      files: [],
    },
    after: {
      video: [{ label: 'DE ASS', tone: 'sub' }, { label: 'DE SRT', tone: 'sub', state: 'removed' }, { label: 'DE Forced', tone: 'sub' }, { label: 'DE SDH', tone: 'sub', state: 'removed' }],
      files: [],
    },
  },
  sdh: {
    before: { video: [JA, { label: 'EN SDH', tone: 'sub' }], files: [] },
    after: { video: [JA, { label: 'EN SDH', tone: 'sub' }], files: [{ label: 'Episode.en.srt', tone: 'file', state: 'new' }] },
  },
  audio_cleanup: {
    before: { video: [JA, DE_AUDIO, RU], files: [] },
    after: { video: [JA, DE_AUDIO, { ...RU, state: 'removed' }], files: [{ label: 'Video-Backup (Trash)', tone: 'backup', state: 'new' }] },
  },
}
