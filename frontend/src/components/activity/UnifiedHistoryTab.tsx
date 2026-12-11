/**
 * UnifiedHistoryTab — Activity → History.
 *
 * Shows the central action log: every automatic and manual action, filterable
 * by group, series, trigger and text. The download history with its
 * provider/score detail and rollback stays reachable from inside the view.
 */
import { ActionLogView } from '@/components/activity/ActionLogView'

export function UnifiedHistoryTab() {
  return <ActionLogView />
}
