/**
 * Formatting helpers for the action log (History). Pure functions over an
 * ActionLogEntry; the i18n texts live in activity.json under history.log.
 */
import type { TFunction } from 'i18next'
import {
  Activity, Download, Languages, PackageOpen, RefreshCw, Search, Sparkles, Trash2, Wrench,
  type LucideIcon,
} from 'lucide-react'
import type { ActionGroup, ActionLogEntry, ActionTrigger } from '@/api/system/activity'

export const GROUPS: ActionGroup[] = [
  'download', 'translation', 'extraction', 'cleanup', 'delete', 'scan', 'sync', 'repair', 'other',
]

export const GROUP_ICONS: Record<ActionGroup, LucideIcon> = {
  download: Download,
  translation: Languages,
  extraction: PackageOpen,
  cleanup: Sparkles,
  delete: Trash2,
  scan: Search,
  sync: RefreshCw,
  repair: Wrench,
  other: Activity,
}

/** Trigger filter choices → the triggers they send to the API. */
export const TRIGGER_CHOICES: Record<string, ActionTrigger[]> = {
  all: [],
  automatic: ['schedule', 'automation', 'webhook'],
  manual: ['manual'],
}

export function isAutomatic(trigger: ActionTrigger | null): boolean {
  return trigger === 'schedule' || trigger === 'automation' || trigger === 'webhook'
}

function num(value: unknown): number | undefined {
  return typeof value === 'number' ? value : undefined
}

/** "Hell's Paradise · S01E03: Schild-Zeilen entfernt" (subject part only when known). */
export function headline(entry: ActionLogEntry, t: TFunction): string {
  const params = entry.params ?? {}
  const summary = t(`history.log.summary.${entry.summary_key}`, {
    ...params,
    defaultValue: t(`history.log.summary.${entry.action}`, {
      defaultValue: t('history.log.summary.other'),
    }),
  })
  const subject = [entry.subject_title, entry.episode_label].filter(Boolean).join(' · ')
  return subject ? `${subject}: ${summary}` : summary
}

/** Action-specific facts from params/details, e.g. the counts of a search run. */
export function factLine(entry: ActionLogEntry, t: TFunction): string | null {
  const v = { ...(entry.details ?? {}), ...(entry.params ?? {}) }
  switch (entry.action) {
    case 'searched':
      if (num(v.processed) === undefined) return null
      return t('history.log.detail.search', {
        processed: v.processed, found: num(v.found) ?? 0, failed: num(v.failed) ?? 0,
      })
    case 'scanned':
      if (num(v.added) === undefined) return null
      return t('history.log.detail.scan', { added: v.added, removed: num(v.removed) ?? 0 })
    case 'stream_swept':
      if (num(v.removed_subtitle_tracks) === undefined) return null
      return t('history.log.detail.tracks_removed', { count: v.removed_subtitle_tracks })
    case 'translated':
      if (num(v.untranslated) === undefined) return null
      return t('history.log.detail.untranslated', { count: v.untranslated })
    case 'extracted':
      if (num(v.extracted_count) === undefined) return null
      return t('history.log.detail.extracted_count', { count: v.extracted_count })
    case 'downloaded':
    case 'upgraded': {
      const parts = []
      if (typeof v.provider === 'string' && v.provider) {
        parts.push(t('history.log.detail.provider', { provider: v.provider }))
      }
      if (num(v.score) !== undefined) parts.push(t('history.log.detail.score', { score: v.score }))
      return parts.length ? parts.join(' · ') : null
    }
    default:
      return null
  }
}

export function languageName(code: string | null, locale: string): string | null {
  if (!code) return null
  try {
    return new Intl.DisplayNames([locale], { type: 'language' }).of(code) ?? code
  } catch {
    return code // not a BCP 47 code (e.g. "und-forced"); show it as stored
  }
}

const RELATIVE_STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['day', 86_400], ['hour', 3_600], ['minute', 60],
]

export function relativeTime(iso: string, locale: string, now = Date.now()): string {
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000)
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' })
  for (const [unit, size] of RELATIVE_STEPS) {
    if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit)
  }
  return rtf.format(0, 'minute')
}

/** "10.01." in German, "01/10" in English: the undo deadline. */
export function shortDate(iso: string, locale: string): string {
  return new Date(iso).toLocaleDateString(locale, { day: '2-digit', month: '2-digit' })
}

export function fileName(path: string | null): string {
  if (!path) return ''
  return path.split(/[\\/]/).pop() ?? path
}
