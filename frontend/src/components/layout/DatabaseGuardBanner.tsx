import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useHealth } from '@/hooks/useApi'
import { createDatabaseBackup } from '@/api/health'

/**
 * Red bar shown when the boot-time database checks found a problem: a failed
 * quick_check or a data directory that is not on a persistent volume.
 * "Cannot tell" (persistent === null) never shows anything.
 */
export function DatabaseGuardBanner() {
  const { t } = useTranslation('common')
  const { data: health } = useHealth()
  const [state, setState] = useState<{ kind: 'idle' | 'busy' | 'done' | 'error'; name?: string }>({
    kind: 'idle',
  })

  const db = health?.database
  if (!db?.needs_attention) return null

  const corrupt = db.quick_check.status === 'failed'
  const ephemeral = db.persistent_volume.persistent === false

  async function backupNow() {
    setState({ kind: 'busy' })
    try {
      const res = await createDatabaseBackup()
      setState({ kind: 'done', name: res.filename })
    } catch {
      setState({ kind: 'error' })
    }
  }

  return (
    <div
      data-testid="database-guard-banner"
      role="alert"
      className="relative z-30 flex flex-wrap items-center justify-center gap-2 border-b border-red-400/30 bg-red-500/10 px-4 py-2 text-center text-xs text-red-300"
    >
      <span
        data-testid="database-guard-pill"
        className="rounded-full bg-red-500 px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-white"
      >
        {t('databaseGuard.pill')}
      </span>
      {corrupt && (
        <span data-testid="database-guard-corrupt">
          {t('databaseGuard.corrupt', { message: db.quick_check.message })}
        </span>
      )}
      {ephemeral && <span data-testid="database-guard-ephemeral">{t('databaseGuard.ephemeral')}</span>}
      <button
        type="button"
        data-testid="database-guard-backup"
        onClick={backupNow}
        disabled={state.kind === 'busy'}
        className="rounded-full border border-red-400/40 px-2 py-0.5 hover:bg-red-400/10 disabled:opacity-60"
      >
        {state.kind === 'busy' ? t('databaseGuard.backingUp') : t('databaseGuard.backupNow')}
      </button>
      {state.kind === 'done' && (
        <span data-testid="database-guard-done">
          {t('databaseGuard.backupDone', { name: state.name })}
        </span>
      )}
      {state.kind === 'error' && (
        <span data-testid="database-guard-error">{t('databaseGuard.backupFailed')}</span>
      )}
    </div>
  )
}
