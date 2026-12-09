/**
 * Confirmation for everything that can delete or rewrite library data.
 *
 * Shows a red "use at your own risk" warning, what is removed, how long a backup lives, up to a
 * few real before/after examples from the user's own library and a required checkbox. The
 * confirm button stays disabled until the box is ticked; cancel and Esc leave everything off.
 * Examples come as an array or from a loader that runs while the dialog is open.
 */
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, TriangleAlert } from 'lucide-react'

export interface DangerExample {
  label: string
  before: string
  after: string
}

export interface DangerConfirmDialogProps {
  open: boolean
  title: string
  /** What the function deletes or rewrites, in plain words. */
  what: string
  /** Overrides the default note on how long removed data can be restored. */
  retention?: string
  /** Examples already at hand (a loaded preview). */
  examples?: DangerExample[]
  /** Loads examples while the dialog is open; used when `examples` is not given. */
  loadExamples?: () => Promise<DangerExample[]>
  /** Shown instead of the default empty hint when there is nothing to show or no preview exists. */
  emptyHint?: string
  confirmLabel: string
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}

type LoadState = { status: 'loading' } | { status: 'done'; items: DangerExample[] } | { status: 'failed' }

function useExamples(
  open: boolean,
  examples: DangerExample[] | undefined,
  load: (() => Promise<DangerExample[]>) | undefined,
): LoadState {
  const [state, setState] = useState<LoadState>({ status: 'loading' })
  const loadRef = useRef(load)
  loadRef.current = load
  useEffect(() => {
    if (!open || examples !== undefined) return
    const loader = loadRef.current
    if (!loader) {
      setState({ status: 'done', items: [] })
      return
    }
    let alive = true
    setState({ status: 'loading' })
    loader().then(
      (items) => alive && setState({ status: 'done', items }),
      () => alive && setState({ status: 'failed' }),
    )
    return () => {
      alive = false
    }
  }, [open, examples])
  return examples !== undefined ? { status: 'done', items: examples } : state
}

export function DangerConfirmDialog(props: DangerConfirmDialogProps) {
  const { open, title, what, retention, examples, loadExamples, emptyHint } = props
  const { confirmLabel, busy = false, onConfirm, onCancel } = props
  const { t } = useTranslation('common')
  const uid = useId()
  const [understood, setUnderstood] = useState(false)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)
  const state = useExamples(open, examples, loadExamples)

  useEffect(() => {
    if (open) {
      setUnderstood(false)
      cancelRef.current?.focus()
    }
  }, [open])

  if (!open) return null

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape') {
      e.stopPropagation()
      onCancel()
      return
    }
    if (e.key !== 'Tab' || !dialogRef.current) return
    // Keep focus inside the dialog.
    const focusable = Array.from(
      dialogRef.current.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled)'),
    )
    if (focusable.length === 0) return
    const first = focusable[0]
    const last = focusable[focusable.length - 1]
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault()
      first.focus()
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onCancel()
      }}
    >
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={`${uid}-title`}
        aria-describedby={`${uid}-what`}
        onKeyDown={onKeyDown}
        className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-lg border-2 border-error bg-surface"
      >
        <div className="flex items-center gap-2 bg-error px-4 py-3 text-white">
          <TriangleAlert size={20} className="shrink-0" aria-hidden />
          <p className="text-base font-bold uppercase tracking-wide">{t('danger.warning')}</p>
        </div>
        <div className="space-y-3 px-4 py-3">
          <h2 id={`${uid}-title`} className="text-sm font-semibold text-foreground">
            {title}
          </h2>
          <p id={`${uid}-what`} className="text-sm text-secondary">
            {what}
          </p>
          <p className="rounded border border-error bg-error-bg px-2 py-1.5 text-xs text-error">
            {retention ?? t('danger.retention')}
          </p>

          <div className="space-y-1.5" data-testid="danger-examples">
            <p className="text-xs font-semibold text-foreground">{t('danger.examples_heading')}</p>
            {state.status === 'loading' && (
              <p className="flex items-center gap-2 text-xs text-muted">
                <Loader2 size={13} className="animate-spin" aria-hidden />
                {t('danger.examples_loading')}
              </p>
            )}
            {state.status === 'failed' && (
              <p className="text-xs text-muted">{t('danger.examples_failed')}</p>
            )}
            {state.status === 'done' && state.items.length === 0 && (
              <p className="text-xs text-muted">{emptyHint ?? t('danger.examples_empty')}</p>
            )}
            {state.status === 'done' &&
              state.items.map((ex, i) => (
                <div key={`${ex.label}-${i}`} className="rounded border border-border bg-page p-2 text-xs">
                  <p className="break-all font-medium text-foreground">{ex.label}</p>
                  <p className="text-muted">
                    {t('danger.before')}: <span className="text-foreground">{ex.before}</span>
                  </p>
                  <p className="text-muted">
                    {t('danger.after')}: <span className="text-error">{ex.after}</span>
                  </p>
                </div>
              ))}
          </div>

          <label className="flex items-start gap-2 text-xs text-foreground">
            <input
              type="checkbox"
              checked={understood}
              onChange={(e) => setUnderstood(e.target.checked)}
              className="mt-0.5"
            />
            <span>{t('danger.understood')}</span>
          </label>
        </div>
        <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
          <button
            ref={cancelRef}
            type="button"
            onClick={onCancel}
            className="rounded border border-border px-3 py-1.5 text-sm text-secondary"
          >
            {t('danger.cancel')}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={!understood || busy}
            className="rounded bg-error px-3 py-1.5 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
