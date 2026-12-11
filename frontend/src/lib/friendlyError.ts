/** Plain-language reasons for the error texts Sublarr's jobs end with. */

const PATTERNS: ReadonlyArray<readonly [RegExp, string]> = [
  [/No usable translation backend/i, 'no_backend'],
  [/HTTPConnectionPool|Connection refused|Max retries exceeded|Connection (reset|aborted)/i, 'backend_unreachable'],
  [/returned \d+ lines after retry/i, 'line_count'],
  [/target_lang.*deprecated/i, 'deepl_language'],
  [/No dialog lines found/i, 'no_dialogue'],
  [/looks like signs only/i, 'signs_only'],
  [/No source subtitle found/i, 'no_source'],
  [/Server restarted/i, 'restarted'],
  [/ffprobe failed/i, 'unreadable_video'],
  [/asked to stop after/i, 'stopped'],
  [/ffsubsync .*(shift|scale factor)/i, 'sync_implausible'],
  [/Permission denied/i, 'permission'],
  [/No suitable subtitle stream/i, 'no_stream'],
  [/no longer exists/i, 'gone'],
  [/File not found|No such file/i, 'file_missing'],
  [/time(d)? ?out/i, 'timeout'],
]

/** Translation key suffix (`friendly_error.<key>`) for a raw error text, or null if unknown. */
export function friendlyErrorKey(raw: string | null | undefined): string | null {
  if (!raw) return null
  return PATTERNS.find(([pattern]) => pattern.test(raw))?.[1] ?? null
}
