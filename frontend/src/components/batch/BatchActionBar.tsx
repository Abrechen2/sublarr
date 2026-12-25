/**
 * Floating batch action bar shown at the bottom of the screen when items are selected.
 *
 * Renders: "{N} items selected . [Ignore] [Unignore] [Blacklist] [Export] [Clear]"
 * Disappears when selection count drops to 0.
 */
import { useState, useRef, useEffect } from 'react'
import { X, EyeOff, Eye, Ban, Download, Layers, Languages, RotateCcw } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useSelectionStore } from '@/stores/selectionStore'
import { useBatchAction, useBatchTranslate } from '@/hooks/useApi'
import { batchExtractEmbedded } from '@/api/client'
import { toast } from '@/components/shared/Toast'
import type { BatchAction, FilterScope } from '@/lib/types'

interface BatchActionDef {
  action: BatchAction
  label: string
  icon: React.ReactNode
  variant?: 'default' | 'destructive'
}

interface Props {
  scope: FilterScope
  /** Which actions to show for this page */
  actions?: BatchAction[]
  onActionComplete?: (action: BatchAction, result: unknown) => void
}

export function BatchActionBar({ scope, actions = ['ignore', 'unignore', 'blacklist', 'export', 'extract', 'translate'], onActionComplete }: Props) {
  const { t } = useTranslation('common')
  const count = useSelectionStore((s) => s.getCount(scope))
  const getSelectedArray = useSelectionStore((s) => s.getSelectedArray)
  const clearSelection = useSelectionStore((s) => s.clearSelection)
  const batchMutation = useBatchAction()
  const translateMutation = useBatchTranslate()
  const [extracting, setExtracting] = useState(false)
  const [lastResult, setLastResult] = useState<string | null>(null)
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const ACTION_DEFS: BatchActionDef[] = [
    { action: 'ignore',    label: t('batch.ignore'),    icon: <EyeOff className="h-3.5 w-3.5" /> },
    { action: 'unignore',  label: t('batch.unignore'),  icon: <Eye className="h-3.5 w-3.5" /> },
    { action: 'blacklist', label: t('batch.blacklist'),  icon: <Ban className="h-3.5 w-3.5" />, variant: 'destructive' },
    { action: 'export',    label: t('batch.export'),     icon: <Download className="h-3.5 w-3.5" /> },
    { action: 'extract',   label: t('batch.extract'),    icon: <Layers className="h-3.5 w-3.5" /> },
    { action: 'translate', label: t('batch.translate'),  icon: <Languages className="h-3.5 w-3.5" /> },
    { action: 'reset_attempts', label: t('batch.resetAttempts'), icon: <RotateCcw className="h-3.5 w-3.5" /> },
  ]

  // Fix 1: Clean up pending setTimeout on unmount to avoid state update on unmounted component
  useEffect(() => {
    return () => {
      if (timeoutRef.current) clearTimeout(timeoutRef.current)
    }
  }, [])

  if (count === 0) return null

  const handleAction = async (action: BatchAction) => {
    const ids = getSelectedArray(scope)
    if (ids.length === 0) return

    if (action === 'extract') {
      try {
        setExtracting(true)
        const result = await batchExtractEmbedded(ids)
        const queued = result.status === 'started' ? result.total_items : 0
        if (queued > 0) toast(t('batch.extract_queued', { count: queued }))
        else toast(t('batch.extract_none'), 'info')
        clearSelection(scope)
        onActionComplete?.(action, { queued })
      } catch {
        toast(t('batch.extract_failed'), 'error')
      } finally {
        setExtracting(false)
      }
      return
    }
    if (action === 'translate') {
      try {
        const result = await translateMutation.mutateAsync(ids)
        setLastResult(t('batch.queued_translation', { count: result.queued }))
        timeoutRef.current = setTimeout(() => setLastResult(null), 3000)
        clearSelection(scope)
        onActionComplete?.(action, result)
      } catch {
        toast(t('batch.translate_failed'), 'error')
      }
      return
    }
    if (action === 'export') {
      // Export: trigger download of selected item IDs as JSON
      const result = await batchMutation.mutateAsync({ itemIds: ids, action })
      const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      const timestamp = new Date().getTime()
      a.download = `sublarr-export-${scope}-${String(timestamp)}.json`
      a.click()
      URL.revokeObjectURL(url)
      onActionComplete?.(action, result)
      return
    }

    const result = await batchMutation.mutateAsync({ itemIds: ids, action })
    setLastResult(t('batch.items_updated', { count: result.affected }))
    timeoutRef.current = setTimeout(() => setLastResult(null), 3000)
    clearSelection(scope)
    onActionComplete?.(action, result)
  }

  const visibleActions = ACTION_DEFS.filter((a) => actions.includes(a.action))

  return (
    // Phones: full width with a 12 px gutter, wrapping, above the bottom nav and
    // the floating action button. A centred single-row pill was 844 px wide at
    // 390 px and left 5 of 8 actions off screen (VM test of 1.14.3-rc.4).
    // From md (bottom nav hidden) it moves down but keeps wrapping: the pill is
    // ~844 px wide and ran off both edges at 768 px (VM test of 1.14.4-rc.2).
    // From lg up: the centred single-row pill.
    <div
      role="toolbar"
      aria-label={t('batch.itemsSelected', { count })}
      className="fixed z-40 left-3 right-3 bottom-24 flex flex-wrap items-center justify-center gap-2 px-4 py-2.5 bg-surface border border-border rounded-2xl shadow-2xl shadow-black/20 md:bottom-6 lg:left-1/2 lg:right-auto lg:-translate-x-1/2 lg:flex-nowrap lg:rounded-full"
    >
      <span className="text-sm font-medium text-foreground mr-1">
        {t('batch.itemsSelected', { count })}
      </span>
      <div className="h-4 w-px bg-border mx-1" />

      {visibleActions.map((def) => (
        <button
          key={def.action}
          onClick={() => void handleAction(def.action)}
          disabled={extracting || batchMutation.isPending || translateMutation.isPending}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium transition-colors
            ${def.variant === 'destructive'
              ? 'bg-error/10 text-error hover:bg-error/20'
              : 'bg-surface-hover text-muted hover:bg-accent hover:text-foreground'
            } disabled:opacity-50`}
        >
          {def.icon}
          {def.label}
        </button>
      ))}

      {lastResult && (
        <span className="text-xs ml-1 text-success">{lastResult}</span>
      )}

      <div className="h-4 w-px bg-border mx-1" />
      <button
        onClick={() => clearSelection(scope)}
        className="p-1 text-muted hover:text-foreground rounded-full"
        aria-label={t('batch.clearSelection')}
      >
        <X className="h-4 w-4" />
      </button>
    </div>
  )
}
