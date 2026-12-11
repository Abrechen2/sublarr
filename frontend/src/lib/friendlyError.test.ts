import { describe, it, expect } from 'vitest'
import { friendlyErrorKey } from './friendlyError'
import { categoryOf, ACTION_CATEGORIES } from './actionCategories'
import de from '@/i18n/locales/de/common.json'
import en from '@/i18n/locales/en/common.json'

const REAL_ERRORS: Array<[string, string]> = [
  ["Translation failed on batch 3: No usable translation backend in fallback chain ['ollama']", 'no_backend'],
  ['Translation failed on batch 2: All backends failed. Last error: ollama returned 41 lines after retry, expected 43', 'line_count'],
  ["HTTPConnectionPool(host='10.0.0.2', port=11434): Max retries exceeded", 'backend_unreachable'],
  ['No source subtitle found to translate from', 'no_source'],
  ['No dialog lines found to translate', 'no_dialogue'],
  ['Source subtitle looks like signs only, not the full dialogue: 12 dialogue lines in 22 min', 'signs_only'],
  ['ffprobe failed: /media/Filme/X/X.mkv', 'unreadable_video'],
  ['Server restarted — job interrupted', 'restarted'],
  ['ffsubsync shift 9000ms exceeds sanity threshold 5000ms', 'sync_implausible'],
  ["[Errno 13] Permission denied: '/media/X.srt'", 'permission'],
]

describe('friendlyErrorKey', () => {
  it.each(REAL_ERRORS)('names %s', (raw, key) => {
    expect(friendlyErrorKey(raw)).toBe(key)
  })

  it('gives up on texts it does not know and on nothing', () => {
    expect(friendlyErrorKey('something new broke')).toBeNull()
    expect(friendlyErrorKey(null)).toBeNull()
  })

  it('has a sentence in both languages for every key', () => {
    for (const [, key] of REAL_ERRORS) {
      expect((de.friendly_error as Record<string, string>)[key], `de ${key}`).toBeTruthy()
      expect((en.friendly_error as Record<string, string>)[key], `en ${key}`).toBeTruthy()
    }
  })
})

describe('categoryOf', () => {
  it('sorts queue tasks and runs into one kind each', () => {
    expect(categoryOf('sidecar_translate')).toBe('translation')
    expect(categoryOf('auto_sync')).toBe('sync')
    expect(categoryOf('stream_sweep')).toBe('extraction')
    expect(categoryOf('no_such_task')).toBe('other')
  })

  it('names every category in both languages', () => {
    for (const c of ACTION_CATEGORIES) {
      expect((de.categories as Record<string, string>)[c], `de ${c}`).toBeTruthy()
      expect((en.categories as Record<string, string>)[c], `en ${c}`).toBeTruthy()
    }
  })
})
