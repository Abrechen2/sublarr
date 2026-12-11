import { useTranslation } from 'react-i18next'
import { friendlyErrorKey } from '@/lib/friendlyError'
import type { Subject } from '@/hooks/useActivityNow'

/** Show or movie name, with the release year in front of nothing else: "Gachiakuta (2025)". */
export function SeriesCell({ subject }: { subject: Subject }) {
  const title = subject.series_title
  const shown = subject.year && !/\(\d{4}\)/.test(title) ? `${title} (${subject.year})` : title
  return <span className="font-medium text-[var(--text-primary)]">{shown}</span>
}

/** "S01E15", or a dash for a movie. */
export function EpisodeCell({ subject }: { subject: Subject }) {
  return <span className="text-[var(--text-secondary)]">{subject.season_episode || '–'}</span>
}

/** A language code as a small outlined pill, "DE". */
export function LanguagePill({ code }: { code?: string | null }) {
  if (!code) return <span className="text-[var(--text-muted)]">–</span>
  return (
    <span className="inline-block rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] font-medium uppercase text-[var(--text-secondary)]">
      {code}
    </span>
  )
}

/** The reason in plain words; the raw text stays one click away. */
export function ErrorInfo({ error }: { error: string | null }) {
  const { t } = useTranslation('common')
  if (!error) return null
  const key = friendlyErrorKey(error)
  return (
    <details className="text-xs">
      <summary className="cursor-pointer list-none text-[var(--error)]">
        {t(`friendly_error.${key ?? 'unknown'}`)}
      </summary>
      <div className="mt-1 break-words rounded bg-[var(--bg-elevated)] px-2 py-1 font-mono text-[11px] text-[var(--text-muted)]">
        <span className="font-sans">{t('friendly_error.details')}: </span>
        {error}
      </div>
    </details>
  )
}
