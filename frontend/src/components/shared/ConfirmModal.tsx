import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

interface Props {
  open: boolean
  title: string
  message: ReactNode
  confirmLabel?: string
  /** A request is under way: both buttons stay inert so it cannot be sent twice. */
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmModal({ open, title, message, confirmLabel = 'Confirm', busy = false, onConfirm, onCancel }: Props) {
  const { t } = useTranslation('common')
  if (!open) return null
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ backgroundColor: 'rgba(0,0,0,0.6)' }}
      onClick={(e) => { if (e.target === e.currentTarget) onCancel() }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-modal-title"
        className="w-full max-w-sm rounded-lg"
        style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}
      >
        <div className="px-4 py-3" style={{ borderBottom: '1px solid var(--border)' }}>
          <h2 id="confirm-modal-title" className="font-semibold text-sm" style={{ color: 'var(--text-primary)' }}>
            {title}
          </h2>
        </div>
        <div className="px-4 py-3">
          <div className="text-sm" style={{ color: 'var(--text-secondary)' }}>{message}</div>
        </div>
        <div className="flex justify-end gap-2 px-4 py-3" style={{ borderTop: '1px solid var(--border)' }}>
          <button
            onClick={onCancel}
            disabled={busy}
            className="rounded px-3 py-1.5 text-sm disabled:opacity-50"
            style={{ color: 'var(--text-secondary)', border: '1px solid var(--border)' }}
          >
            {t('ui.cancel', { defaultValue: 'Cancel' })}
          </button>
          <button
            autoFocus
            onClick={busy ? undefined : onConfirm}
            disabled={busy}
            className="rounded px-3 py-1.5 text-sm font-semibold disabled:opacity-50"
            style={{ backgroundColor: 'var(--color-error)', color: '#fff' }}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
