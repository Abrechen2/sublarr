import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Info } from 'lucide-react'
import { TrackDiagram } from './TrackDiagram'
import { LinesDiagram } from './LinesDiagram'
import { EXPLAINERS, type ExplainerTopic } from './explainers'

/** Room kept free at the bottom of the window for the fixed status bar. */
const BOTTOM_RESERVE_PX = 48
const SIDE_MARGIN_PX = 16

/** Info button that opens a small before/after picture of what a setting does. */
export function ExplainerButton({ topic }: { readonly topic: ExplainerTopic }) {
  const { t } = useTranslation('settings')
  const [open, setOpen] = useState(false)
  const [flipUp, setFlipUp] = useState(false)
  const [alignRight, setAlignRight] = useState(false)
  const [shiftRight, setShiftRight] = useState(0)
  const wrapRef = useRef<HTMLSpanElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const panelId = useId()
  const def = EXPLAINERS[topic]

  // Near the end of a page the panel would sit behind the status bar and the
  // page cannot scroll further; open it upwards when it does not fit below.
  useLayoutEffect(() => {
    if (!open || !wrapRef.current || !panelRef.current) return
    const trigger = wrapRef.current.getBoundingClientRect()
    const height = panelRef.current.offsetHeight
    const fitsBelow = trigger.bottom + 8 + height <= window.innerHeight - BOTTOM_RESERVE_PX
    setFlipUp(!fitsBelow && trigger.top - 8 - height >= 0)
    // Same for the right edge: a button near it opens the panel towards the left.
    const width = panelRef.current.offsetWidth
    const toLeft = trigger.left + width > window.innerWidth - SIDE_MARGIN_PX
    setAlignRight(toLeft)
    // On a narrow screen neither side has room: move it back inside the window.
    setShiftRight(toLeft ? Math.max(0, SIDE_MARGIN_PX - (trigger.right - width)) : 0)
  }, [open])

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
          ref={panelRef}
          role="dialog"
          aria-label={t(`explainers.${topic}.title`)}
          data-testid={`explainer-panel-${topic}`}
          style={shiftRight ? { right: -shiftRight } : undefined}
          className={`absolute ${alignRight ? 'right-0' : 'left-0'} z-30 ${flipUp ? 'bottom-full mb-2' : 'top-full mt-2'} w-[min(560px,86vw)] rounded-lg border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2.5 shadow-lg`}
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
