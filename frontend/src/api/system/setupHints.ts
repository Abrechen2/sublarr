import { api } from '@/api/core'

export interface SetupHint {
  id: string
  severity: 'required' | 'problem' | 'recommended'
  /** Settings page where the hint is dealt with. */
  path: string
  /** Setting key to highlight on that page, if it supports that. */
  field: string | null
  /** Settings that change files; their confirmation text is shown with the hint. */
  risk_keys: string[]
  warnings: string[]
  params: Record<string, string>
  dismissed: boolean
}

export interface SetupHints {
  hints: SetupHint[]
  /** Hints that are not hidden: the badge number. */
  count: number
  /** A reachability check has not answered yet. */
  checking: boolean
}

export async function getSetupHints(): Promise<SetupHints> {
  const { data } = await api.get('/system/setup-hints')
  return data
}

export async function setSetupHintDismissed(id: string, dismissed: boolean): Promise<void> {
  const url = `/system/setup-hints/${encodeURIComponent(id)}/dismiss`
  await (dismissed ? api.post(url) : api.delete(url))
}
