import { useState, useRef, useEffect, useId, useLayoutEffect } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { Info } from 'lucide-react'

interface InfoTooltipProps {
  text: string
  className?: string
}

export function InfoTooltip({ text, className = '' }: InfoTooltipProps) {
  const { t } = useTranslation('common')
  const [mode, setMode] = useState<'closed' | 'preview' | 'pinned'>('closed')
  const visible = mode !== 'closed'
  const ref = useRef<HTMLButtonElement>(null)
  const tip = useRef<HTMLDivElement>(null)
  const tooltipId = useId()
  const preview = () => setMode(old => old === 'closed' ? 'preview' : old)
  const leave = () => setMode(old => old === 'preview' ? 'closed' : old)

  useLayoutEffect(() => {
    if (!visible) return
    const position = () => {
      const box = tip.current
      const anchor = ref.current?.getBoundingClientRect()
      if (!box || !anchor) return
      const margin = 8
      const center = anchor.left + (anchor.width - box.offsetWidth) / 2
      const above = anchor.top - box.offsetHeight - margin
      box.style.left = Math.max(margin, Math.min(center, innerWidth - box.offsetWidth - margin)) + 'px'
      box.style.top = Math.max(margin, above >= margin ? above :
        Math.min(anchor.bottom + margin, innerHeight - box.offsetHeight - margin)) + 'px'
    }
    position()
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    return () => {
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
    }
  }, [visible, text])

  useEffect(() => {
    if (!visible) return
    const outside = (e: Event) => {
      if (!ref.current?.contains(e.target as Node) && !tip.current?.contains(e.target as Node)) setMode('closed')
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMode('closed')
    }
    document.addEventListener('keydown', escape)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    return () => {
      document.removeEventListener('keydown', escape)
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
    }
  }, [visible])

  return <span className={`inline-flex items-center ${className}`}>
    <button ref={ref} type="button" aria-label={t('more_info')} aria-expanded={visible}
      aria-describedby={visible ? tooltipId : undefined}
      className="inline-flex size-7 items-center justify-center rounded-full text-muted hover:text-accent focus-visible:outline-accent"
      onMouseEnter={preview} onMouseLeave={leave} onFocus={preview} onBlur={leave}
      onClick={e => { e.stopPropagation(); setMode(old => old === 'pinned' ? 'closed' : 'pinned') }}>
      <Info size={15} />
    </button>
    {visible && createPortal(<div ref={tip} id={tooltipId} role="tooltip"
      className="fixed z-[9999] max-h-[80vh] overflow-auto w-72 max-w-[calc(100vw-16px)] rounded-lg border border-border bg-elevated p-3 text-xs leading-relaxed text-foreground shadow-lg">
      {text}
    </div>, ref.current?.closest('dialog') ?? document.body)}
  </span>
}
