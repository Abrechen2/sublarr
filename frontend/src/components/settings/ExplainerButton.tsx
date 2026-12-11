import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Info } from 'lucide-react'
import { TrackDiagram } from './TrackDiagram'
import { LinesDiagram } from './LinesDiagram'
import { EXPLAINERS, type ExplainerTopic } from './explainers'

/** Info button that opens a small before/after picture of what a setting does. */
export function ExplainerButton({ topic }: { readonly topic: ExplainerTopic }) {
  const { t } = useTranslation('settings')
  const [open, setOpen] = useState(false)
  const wrapRef = useRef<HTMLSpanElement>(null)
  const panelId = useId()
  const def = EXPLAINERS[topic]

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onDown)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onDown)
    }
  }, [open])

  return (
    <span ref={wrapRef} className="relative inline-flex">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-label={t('explainers.show', 'Show an example')}
        data-testid={`explainer-button-${topic}`}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1 text-[11px] px-1.5 py-0.5 rounded cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
        style={{
          color: 'var(--accent)',
          backgroundColor: open ? 'var(--accent-bg)' : 'transparent',
        }}
      >
        <Info size={13} />
        {t('explainers.example', 'Example')}
      </button>
      {open && (
        <div
          id={panelId}
          role="dialog"
          aria-label={t(`explainers.${topic}.title`)}
          data-testid={`explainer-panel-${topic}`}
          className="absolute left-0 top-full mt-2 z-30 w-[min(560px,86vw)] rounded-lg border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2.5 shadow-lg"
        >
          <p className="m-0 text-[13px] font-semibold text-[var(--text-primary)]">
            {t(`explainers.${topic}.title`)}
          </p>
          {def.kind === 'tracks' ? (
            <TrackDiagram before={def.before} after={def.after} />
          ) : (
            <LinesDiagram before={def.before} after={def.after} />
          )}
          <p className="m-0 text-[12px] leading-relaxed text-[var(--text-secondary)]">
            {t(`explainers.${topic}.text`)}
          </p>
        </div>
      )}
    </span>
  )
}
