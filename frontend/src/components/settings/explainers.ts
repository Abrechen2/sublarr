import type { DiagramState } from './TrackDiagram'
import type { DiagramLine } from './LinesDiagram'

export type ExplainerTopic =
  | 'extract'
  | 'remove_extracted'
  | 'foreign_cleanup'
  | 'variants'
  | 'sdh'
  | 'audio_cleanup'
  | 'keep_und'
  | 'ass_copy'
  | 'sweep_extract'
  | 'sweep_remove'
  | 'sidecar_policy'
  | 'hi_removal'
  | 'credit_removal'
  | 'common_fixes'
  | 'auto_sync'
  | 'auto_translate'
  | 'any_source'
  | 'auto_cleanup'
  | 'wrong_episode'
  | 'duplicate_dialogue'
  | 'sign_cues'

export type ExplainerDef =
  | { readonly kind: 'tracks'; readonly before: DiagramState; readonly after: DiagramState }
  | { readonly kind: 'lines'; readonly before: readonly DiagramLine[]; readonly after: readonly DiagramLine[] }

const tracks = (before: DiagramState, after: DiagramState): ExplainerDef => ({ kind: 'tracks', before, after })
const lines = (before: readonly DiagramLine[], after: readonly DiagramLine[]): ExplainerDef => ({ kind: 'lines', before, after })
const sub = (label: string, state?: 'new' | 'removed' | 'unused') => ({ label, tone: 'sub' as const, state })
const file = (label: string, state?: 'new' | 'removed') => ({ label, tone: 'file' as const, state })
const backup = { label: 'Video-Backup (Trash)', tone: 'backup' as const, state: 'new' as const }

const JA = { label: 'Audio JA', tone: 'audio' } as const
const RU = { label: 'Audio RU', tone: 'audio' } as const
const DE_AUDIO = { label: 'Audio DE', tone: 'audio' } as const

/** Picture data per topic. The words live in settings.json (explainers.<topic>). */
export const EXPLAINERS: Record<ExplainerTopic, ExplainerDef> = {
  extract: tracks(
    { video: [JA, { label: 'Sub EN', tone: 'sub' }, { label: 'Sub DE', tone: 'sub' }, { label: 'Sub FR', tone: 'sub' }], files: [] },
    {
      video: [JA, { label: 'Sub EN', tone: 'sub' }, { label: 'Sub DE', tone: 'sub' }, { label: 'Sub FR', tone: 'sub', state: 'unused' }],
      files: [{ label: 'Episode.en.srt', tone: 'file', state: 'new' }, { label: 'Episode.de.srt', tone: 'file', state: 'new' }],
    },
  ),
  remove_extracted: tracks(
    {
      video: [JA, { label: 'Sub EN', tone: 'sub' }, { label: 'Sub DE', tone: 'sub' }],
      files: [{ label: 'Episode.en.srt', tone: 'file' }, { label: 'Episode.de.srt', tone: 'file' }],
    },
    {
      video: [JA, { label: 'Sub EN', tone: 'sub', state: 'removed' }, { label: 'Sub DE', tone: 'sub', state: 'removed' }],
      files: [
        { label: 'Episode.en.srt', tone: 'file' },
        { label: 'Episode.de.srt', tone: 'file' },
        { label: 'Video-Backup (Trash)', tone: 'backup', state: 'new' },
      ],
    },
  ),
  foreign_cleanup: tracks(
    { video: [JA, { label: 'Sub DE', tone: 'sub' }, { label: 'Sub FR', tone: 'sub' }, { label: 'Sub ES', tone: 'sub' }], files: [] },
    {
      video: [JA, { label: 'Sub DE', tone: 'sub' }, { label: 'Sub FR', tone: 'sub', state: 'removed' }, { label: 'Sub ES', tone: 'sub', state: 'removed' }],
      files: [{ label: 'Video-Backup (Trash)', tone: 'backup', state: 'new' }],
    },
  ),
  variants: tracks(
    {
      video: [{ label: 'DE ASS', tone: 'sub' }, { label: 'DE SRT', tone: 'sub' }, { label: 'DE Forced', tone: 'sub' }, { label: 'DE SDH', tone: 'sub' }],
      files: [],
    },
    {
      video: [{ label: 'DE ASS', tone: 'sub' }, { label: 'DE SRT', tone: 'sub', state: 'removed' }, { label: 'DE Forced', tone: 'sub' }, { label: 'DE SDH', tone: 'sub', state: 'removed' }],
      files: [],
    },
  ),
  sdh: tracks(
    { video: [JA, { label: 'EN SDH', tone: 'sub' }], files: [] },
    { video: [JA, { label: 'EN SDH', tone: 'sub' }], files: [{ label: 'Episode.en.srt', tone: 'file', state: 'new' }] },
  ),
  audio_cleanup: tracks(
    { video: [JA, DE_AUDIO, RU], files: [] },
    { video: [JA, DE_AUDIO, { ...RU, state: 'removed' }], files: [{ label: 'Video-Backup (Trash)', tone: 'backup', state: 'new' }] },
  ),
  keep_und: tracks(
    { video: [JA, sub('Sub und'), sub('Sub FR')], files: [] },
    { video: [JA, sub('Sub und'), sub('Sub FR', 'removed')], files: [backup] },
  ),
  ass_copy: tracks(
    { video: [JA, sub('Sub EN (ASS)')], files: [] },
    { video: [JA, sub('Sub EN (ASS)')], files: [file('Episode.en.ass', 'new')] },
  ),
  sweep_extract: tracks(
    { video: [JA, sub('Sub EN'), sub('Sub DE'), sub('Sub FR')], files: [] },
    { video: [JA, sub('Sub EN'), sub('Sub DE'), sub('Sub FR')], files: [file('Episode.en.srt', 'new'), file('Episode.de.srt', 'new'), file('Episode.fr.srt', 'new')] },
  ),
  sweep_remove: tracks(
    { video: [JA, sub('Sub DE'), sub('Sub FR')], files: [file('Episode.fr.srt')] },
    { video: [JA, sub('Sub DE'), sub('Sub FR', 'removed')], files: [file('Episode.fr.srt'), backup] },
  ),
  sidecar_policy: tracks(
    { video: [JA, sub('Sub DE (Spur)')], files: [file('Episode.de.srt')] },
    { video: [JA, sub('Sub DE (Spur)', 'removed')], files: [file('Episode.de.srt'), backup] },
  ),
  hi_removal: lines(
    [{ text: 'hi_door' }, { text: 'hi_where' }, { text: 'hi_speaker' }],
    [{ text: 'hi_door', state: 'removed' }, { text: 'hi_where' }, { text: 'hi_speaker_clean', state: 'new' }],
  ),
  credit_removal: lines(
    [{ text: 'credit_translator' }, { text: 'hi_where' }, { text: 'credit_group' }],
    [{ text: 'credit_translator', state: 'removed' }, { text: 'hi_where' }, { text: 'credit_group', state: 'removed' }],
  ),
  common_fixes: lines(
    [{ text: 'fix_spaces' }, { text: 'fix_dots' }, { text: 'fix_quotes' }],
    [{ text: 'fix_spaces_ok', state: 'new' }, { text: 'fix_dots_ok', state: 'new' }, { text: 'fix_quotes_ok', state: 'new' }],
  ),
  auto_sync: lines(
    [{ time: '00:12:05', text: 'hi_where' }, { time: '00:12:09', text: 'hi_speaker_clean' }],
    [{ time: '00:12:03', text: 'hi_where', state: 'new' }, { time: '00:12:07', text: 'hi_speaker_clean', state: 'new' }],
  ),
  auto_translate: tracks(
    { video: [JA], files: [file('Episode.en.srt')] },
    { video: [JA], files: [file('Episode.en.srt'), file('Episode.de.srt', 'new')] },
  ),
  any_source: tracks(
    { video: [JA], files: [file('Episode.fr.srt')] },
    { video: [JA], files: [file('Episode.fr.srt'), file('Episode.de.srt', 'new')] },
  ),
  auto_cleanup: tracks(
    { video: [JA], files: [file('Episode.de.srt'), file('Episode.de.1.srt'), file('Episode.de.srt.bak')] },
    { video: [JA], files: [file('Episode.de.srt'), file('Episode.de.1.srt', 'removed'), file('Episode.de.srt.bak', 'removed')] },
  ),
  wrong_episode: tracks(
    { video: [JA], files: [file('S01E02.de.srt (dialogue of E03)')] },
    { video: [JA], files: [file('S01E02.de.srt', 'removed'), { label: 'Searching again (Wanted)', tone: 'backup', state: 'new' }] },
  ),
  duplicate_dialogue: tracks(
    { video: [JA], files: [file('S01E04.de.srt'), file('S01E05.de.srt (same dialogue)')] },
    { video: [JA], files: [file('S01E04.de.srt'), file('S01E05.de.srt', 'removed'), { label: 'Searching again (Wanted)', tone: 'backup', state: 'new' }] },
  ),
  sign_cues: lines(
    [{ text: 'sign_item_box' }, { text: 'hi_where' }, { text: 'hi_speaker_clean' }],
    [{ text: 'sign_item_box', state: 'removed' }, { text: 'hi_where' }, { text: 'hi_speaker_clean' }],
  ),
}
