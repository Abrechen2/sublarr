import i18n from '@/i18n'
import de from '@/i18n/serverTexts.de.json'

const GERMAN: Readonly<Record<string, string>> = de

/**
 * German text for an English label or help text the backend sends (event names,
 * config fields, scoring rules …). Unknown texts, e.g. from plugins, pass through.
 * `backend/tests/test_server_texts_german.py` keeps the catalog complete.
 */
export function serverText(text: string): string
export function serverText(text: string | undefined): string | undefined
export function serverText(text: string | undefined): string | undefined {
  if (!text || !i18n.language?.startsWith('de')) return text
  return Object.hasOwn(GERMAN, text) ? GERMAN[text] : text
}
