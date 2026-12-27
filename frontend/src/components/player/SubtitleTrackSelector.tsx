import { useTranslation } from 'react-i18next'
import { ChevronDown } from 'lucide-react'
import type { PlayerSubtitleTrack } from '@/lib/types'

interface Props {
  tracks: PlayerSubtitleTrack[]
  activeIndex: number | null
  onChange: (index: number | null) => void
}

export function SubtitleTrackSelector({ tracks, activeIndex, onChange }: Props) {
  const { t: tText } = useTranslation('common')
  const { t } = useTranslation('common')
  if (tracks.length === 0) return null

  return (
    <div className="relative inline-flex items-center gap-1">
      <select
        value={activeIndex ?? -1}
        onChange={(e) => {
          const val = parseInt(e.target.value, 10)
          onChange(val === -1 ? null : val)
        }}
        className="appearance-none bg-transparent text-sm text-[var(--text-muted)] pr-6 cursor-pointer hover:text-[var(--text-primary)] transition-colors"
        aria-label={t('subtitle_track_label')}
      >
        <option value={-1}>{tText('texts.subtitleTrackSelector.off')}</option>
        {tracks.map((t, i) => (
          <option key={t.path} value={i}>
            {t.label}
          </option>
        ))}
      </select>
      <ChevronDown size={12} className="pointer-events-none absolute right-0 text-[var(--text-muted)]" />
    </div>
  )
}
