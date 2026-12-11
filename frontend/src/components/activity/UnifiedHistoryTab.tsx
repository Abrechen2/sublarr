/**
 * UnifiedHistoryTab — Activity → History.
 *
 * Shows the central action log: every automatic and manual action, filterable
 * by group, series, trigger and text, with undo where the server can revert
 * it. The download history with its provider/score detail and rollback stays
 * reachable from inside the view.
 */
import { ActionLogView } from '@/components/activity/ActionLogView'
import { useActionUndo } from '@/hooks/useActionUndo'

export function UnifiedHistoryTab() {
  const { undo, pending } = useActionUndo()
  return <ActionLogView onUndo={(entry) => void undo(entry)} undoPending={pending} />
}
