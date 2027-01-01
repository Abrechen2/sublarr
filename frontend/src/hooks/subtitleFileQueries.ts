import type { QueryClient } from '@tanstack/react-query'

/** Every query that shows subtitle files, their contents, backups, trash or history. */
const SUBTITLE_FILE_KEYS = [
  'trash',
  'activity',
  'library',
  'series',
  'series-subtitles',
  'episode-tracks',
  'subtitle-content',
  'subtitle-parse',
  'subtitle-backup',
  'subtitleBackups',
]

/** Call after an action that moved or replaced subtitle files outside the open page. */
export function invalidateSubtitleFiles(qc: QueryClient): void {
  for (const key of SUBTITLE_FILE_KEYS) void qc.invalidateQueries({ queryKey: [key] })
}
