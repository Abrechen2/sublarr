import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useQueryClient } from '@tanstack/react-query'
import { getHealth } from '@/api/health'
import { clearRestorePaused, useRestorePaused } from '@/lib/restorePause'

/** How often the banner asks whether the restore has finished. */
export const RESTORE_POLL_MS = 3000

/**
 * Shown while the backend answers "restore in progress". Every query that failed
 * meanwhile is fetched again as soon as the backend answers, so the page does not
 * keep showing empty values after the restore (#156).
 */
export function RestorePausedBanner() {
  const { t } = useTranslation('common')
  const queryClient = useQueryClient()
  const paused = useRestorePaused()

  useEffect(() => {
    if (!paused) return
    let stopped = false
    const timer = setInterval(async () => {
      try {
        await getHealth()
      } catch {
        return // still restoring (or unreachable): ask again
      }
      if (stopped) return
      clearRestorePaused()
      void queryClient.invalidateQueries()
    }, RESTORE_POLL_MS)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [paused, queryClient])

  if (!paused) return null
  return (
    <div
      data-testid="restore-paused-banner"
      role="status"
      className="relative z-30 border-b border-warning/30 bg-warning-bg px-4 py-2 text-center text-xs text-warning"
    >
      {t('restorePausedBanner')}
    </div>
  )
}
