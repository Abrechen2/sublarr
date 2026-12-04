/**
 * Active-cue bar — large readable panel that sits above the waveform
 * showing the currently selected cue's index, timing and text.
 *
 * Inspired by Aegisub's audio-editor "current line" bar: the editor
 * never has to switch tabs to know what they're aligning. When no cue
 * is selected, a short hint instructs the user to pick one.
 */

import { useTranslation } from 'react-i18next'
import { formatCueTextForDisplay } from './cueTextDisplay'
import { classifyReadingSpeed, formatCps, type ReadingSpeedLevel } from './readingSpeed'

interface WaveformActiveCueBarProps {
  cueIndex: number | null
  cueCount: number
  startSec: number
  endSec: number
  text: string
}

/** Tailwind text colour per reading-speed level. `ok` stays muted so the badge
 * is informative-but-quiet; problems escalate to warning/error. */
const CPS_LEVEL_CLASS: Record<ReadingSpeedLevel, string> = {
  ok: 'text-muted',
  fast: 'text-warning',
  tooFast: 'text-error',
}

/** Format a non-negative number of seconds as `HH:MM:SS.mmm`. */
function formatTimecode(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) sec = 0
  const totalMs = Math.round(sec * 1000)
  const ms = totalMs % 1000
  const totalSec = Math.floor(totalMs / 1000)
  const s = totalSec % 60
  const totalMin = Math.floor(totalSec / 60)
  const m = totalMin % 60
  const h = Math.floor(totalMin / 60)
  const pad2 = (n: number) => n.toString().padStart(2, '0')
  const pad3 = (n: number) => n.toString().padStart(3, '0')
  return `${pad2(h)}:${pad2(m)}:${pad2(s)}.${pad3(ms)}`
}

export function WaveformActiveCueBar({
  cueIndex,
  cueCount,
  startSec,
  endSec,
  text,
}: WaveformActiveCueBarProps) {
  const { t } = useTranslation('editor')
  if (cueIndex === null) {
    return (
      <div
        role="status"
        aria-live="polite"
        className="rounded border border-dashed border-border bg-surface px-4 py-3 text-sm text-muted"
      >
        {cueCount === 0
          ? t('waveform.cue_bar.no_cues')
          : t('waveform.cue_bar.select_cue')}
      </div>
    )
  }

  const lines = formatCueTextForDisplay(text).split('\n')
  const duration = Math.max(0, endSec - startSec)
  const rs = classifyReadingSpeed(text, startSec, endSec)

  return (
    <div className="rounded border border-accent-dim bg-accent-bg/30 px-4 py-3">
      <div className="flex items-baseline gap-3 text-xs text-muted mb-1.5 flex-wrap">
        <span className="font-medium text-accent">Cue {cueIndex + 1} / {cueCount}</span>
        <span className="tabular-nums">{formatTimecode(startSec)}</span>
        <span aria-hidden="true">→</span>
        <span className="tabular-nums">{formatTimecode(endSec)}</span>
        <span className="text-muted/70">({duration.toFixed(3)} s)</span>
        <span
          className={`tabular-nums font-medium ${CPS_LEVEL_CLASS[rs.level]}`}
          title={
            t('waveform.cue_bar.reading_speed', { chars: rs.chars, cps: formatCps(rs.cps) }) +
            (rs.tooShort ? ` · ${t('waveform.cue_bar.very_short')}` : '') +
            (rs.level === 'tooFast'
              ? ` (${t('waveform.cue_bar.too_fast')})`
              : rs.level === 'fast'
                ? ` (${t('waveform.cue_bar.fast')})`
                : '')
          }
        >
          {formatCps(rs.cps)} CPS
          {rs.tooShort && <span aria-hidden="true"> ⏱</span>}
        </span>
      </div>
      <div className="text-base leading-snug text-foreground">
        {lines.length === 0 || (lines.length === 1 && lines[0] === '') ? (
          <span className="italic text-muted">{t('waveform.cue_bar.empty_cue')}</span>
        ) : (
          lines.map((line, i) => (
            <div key={i}>{line}</div>
          ))
        )}
      </div>
    </div>
  )
}
