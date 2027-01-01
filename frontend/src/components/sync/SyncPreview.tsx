/**
 * Before/after timing preview for sync operations.
 *
 * Shows a table of representative subtitle events with their
 * original and adjusted timestamps for visual comparison.
 */

import type { LostLine, SyncPreviewEvent } from '@/lib/types'
import { useTranslation } from 'react-i18next'

interface SyncPreviewProps {
  events: SyncPreviewEvent[]
  operation: string
  lostCount?: number
  lostLines?: LostLine[]
}

/** 3723004 -> "1:02:03.004" */
function formatMs(ms: number): string {
  const pad = (value: number, length = 2) => String(value).padStart(length, '0')
  const seconds = Math.floor(ms / 1000)
  return `${Math.floor(seconds / 3600)}:${pad(Math.floor(seconds / 60) % 60)}:${pad(seconds % 60)}.${pad(ms % 1000, 3)}`
}

export function SyncPreview({ events, operation, lostCount = 0, lostLines = [] }: SyncPreviewProps) {
  const { t } = useTranslation('common')
  if (events.length === 0) {
    return (
      <div className="text-center py-4 text-xs" style={{ color: 'var(--text-muted)' }}>
        {t('editor:sync_preview.no_events')}
      </div>
    )
  }

  return (
    <div className="space-y-2">
      {lostCount > 0 && (
        <div role="alert" className="text-xs space-y-1" style={{ color: 'var(--error)' }}>
          <p>{t('editor:sync_preview.lost', { count: lostCount })}</p>
          <ul>
            {lostLines.map((line) => (
              <li key={line.index}>
                {formatMs(line.start)}–{formatMs(line.end)} {line.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>
          {t('editor:sync_preview.preview_label', { operation })}
        </span>
        <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
          {t('editor:sync_preview.sample_events', { count: events.length })}
        </span>
      </div>

      <div className="rounded-md overflow-hidden" style={{ border: '1px solid var(--border)' }}>
        <table className="w-full">
          <thead>
            <tr style={{ backgroundColor: 'var(--bg-elevated)', borderBottom: '1px solid var(--border)' }}>
              <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-2 py-1.5" style={{ color: 'var(--text-muted)', width: '40px' }}>#</th>
              <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-2 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('editor:sync_preview.before_start')}</th>
              <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-2 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('editor:sync_preview.before_end')}</th>
              <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-2 py-1.5" style={{ color: 'var(--accent)' }}>{t('editor:sync_preview.after_start')}</th>
              <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-2 py-1.5" style={{ color: 'var(--accent)' }}>{t('editor:sync_preview.after_end')}</th>
              <th className="text-left text-[10px] font-semibold uppercase tracking-wider px-2 py-1.5" style={{ color: 'var(--text-muted)' }}>{t('editor:sync_preview.text_col')}</th>
            </tr>
          </thead>
          <tbody>
            {events.map((evt, i) => {
              const startChanged = evt.before.start !== evt.after.start
              const endChanged = evt.before.end !== evt.after.end
              return (
                <tr
                  key={evt.index}
                  style={{
                    borderBottom: i < events.length - 1 ? '1px solid var(--border)' : undefined,
                    backgroundColor: 'var(--bg-surface)',
                  }}
                >
                  <td
                    className="px-2 py-1.5 text-xs tabular-nums"
                    style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' }}
                  >
                    {evt.index}
                  </td>
                  <td
                    className="px-2 py-1.5 text-xs tabular-nums"
                    style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}
                  >
                    {formatMs(evt.before.start)}
                  </td>
                  <td
                    className="px-2 py-1.5 text-xs tabular-nums"
                    style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}
                  >
                    {formatMs(evt.before.end)}
                  </td>
                  <td
                    className="px-2 py-1.5 text-xs tabular-nums font-medium"
                    style={{
                      fontFamily: 'var(--font-mono)',
                      color: startChanged ? 'var(--accent)' : 'var(--text-secondary)',
                      backgroundColor: startChanged ? 'var(--accent-bg)' : undefined,
                    }}
                  >
                    {formatMs(evt.after.start)}
                  </td>
                  <td
                    className="px-2 py-1.5 text-xs tabular-nums font-medium"
                    style={{
                      fontFamily: 'var(--font-mono)',
                      color: endChanged ? 'var(--accent)' : 'var(--text-secondary)',
                      backgroundColor: endChanged ? 'var(--accent-bg)' : undefined,
                    }}
                  >
                    {formatMs(evt.after.end)}
                  </td>
                  <td
                    className="px-2 py-1.5 text-xs truncate max-w-[200px]"
                    style={{ color: 'var(--text-secondary)' }}
                    title={evt.text}
                  >
                    {evt.text.length > 40 ? evt.text.substring(0, 40) + '...' : evt.text}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
