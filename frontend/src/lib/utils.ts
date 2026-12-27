import i18n from '@/i18n'
import i18next from 'i18next'
import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`
  const hours = Math.floor(seconds / 3600)
  const mins = Math.floor((seconds % 3600) / 60)
  return `${hours}h ${mins}m`
}

export function formatRelativeTime(isoString: string, locale = i18next.resolvedLanguage): string {
  const date = new Date(isoString)
  const now = new Date()
  const diff = (now.getTime() - date.getTime()) / 1000

  if (!Number.isFinite(diff)) return '—'
  if (locale?.startsWith('de')) {
    if (diff < 60) return 'gerade eben'
    if (diff < 3600) return `vor ${Math.floor(diff / 60)} Min.`
    if (diff < 86400) return `vor ${Math.floor(diff / 3600)} Std.`
    const days = Math.floor(diff / 86400)
    return days === 1 ? 'vor 1 Tag' : `vor ${days} Tagen`
  }
  if (diff < 60) return 'just now'
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}

/** Locale-aware thousands formatting — one formatter for every count in the UI. */
export function formatNumber(n: number | null | undefined, locale?: string): string {
  if (n == null || Number.isNaN(n)) return '—'
  return n.toLocaleString(locale ?? (typeof navigator !== 'undefined' ? navigator.language : 'en'))
}

/** Canonical display names for subtitle providers (internal ids are lowercase). */
const PROVIDER_DISPLAY_NAMES: Record<string, string> = {
  opensubtitles: 'OpenSubtitles',
  opensubtitlescom: 'OpenSubtitles.com',
  subdl: 'SubDL',
  jimaku: 'Jimaku',
  animetosho: 'AnimeTosho',
  kitsunekko: 'Kitsunekko',
  subsdump: 'SubsDump',
  addic7ed: 'Addic7ed',
  turkcealtyazi: 'TurkceAltyazi',
  legendasdivx: 'LegendasDivx',
  gestdown: 'Gestdown',
  podnapisi: 'Podnapisi',
  napiprojekt: 'NapiProjekt',
  napisy24: 'Napisy24',
  betaseries: 'BetaSeries',
  subf2m: 'Subf2m',
  subsource: 'SubSource',
  tvsubtitles: 'TVsubtitles',
  get embedded() { return i18n.t('common:texts.providerNames.embedded') },
  whisper: 'Whisper',
}

/** Uniform provider name rendering across dashboard, history, and filters. */
export function formatProviderName(name: string | null | undefined): string {
  if (!name) return '—'
  const key = name.toLowerCase()
  const base = key.endsWith('_subliminal') ? key.slice(0, -'_subliminal'.length) : key
  const display = PROVIDER_DISPLAY_NAMES[base] ?? base.charAt(0).toUpperCase() + base.slice(1)
  return key === base ? display : `${display} (Subliminal)`
}

export function truncatePath(path: string, maxLen: number = 60): string {
  if (path.length <= maxLen) return path
  const parts = path.split('/')
  if (parts.length <= 3) return '...' + path.slice(-maxLen)
  return parts[0] + '/.../' + parts.slice(-2).join('/')
}

export type MediaTitle = {
  title: string
  episodeCode: string | null
  episodeTitle: string | null
}

const QUALITY_SUFFIX = /\s+(WEBDL|WEB-DL|WEBRip|HDTV|BluRay|Bluray|BDRip|DVDRip|REMUX|Remux|SDR|HDR|\d{3,4}p)[\s\-.].*$/i

export function parseMediaTitle(filePath: string): MediaTitle {
  const filename = filePath.split(/[\\/]/).pop() ?? filePath
  const base = filename.replace(/\.[^.]+$/, '')

  // TV episode: "Show Name - S01E01 - Episode Title Quality-Tags"
  const epMatch = base.match(/^(.+?)\s*[-–]\s*([Ss]\d{2}[Ee]\d{2}(?:-[Ee]\d{2})?)\s*[-–]\s*(.+)$/)
  if (epMatch) {
    const title = epMatch[1].trim()
    const code = epMatch[2].toUpperCase()
    const epTitle = epMatch[3].replace(QUALITY_SUFFIX, '').trim()
    return { title, episodeCode: code, episodeTitle: epTitle || null }
  }

  // Movie: strip [brackets] and quality tags
  const movieTitle = base
    .replace(/\s*[[({][^\])}]+[\])}]/g, '')
    .replace(QUALITY_SUFFIX, '')
    .trim()
  return { title: movieTitle, episodeCode: null, episodeTitle: null }
}
