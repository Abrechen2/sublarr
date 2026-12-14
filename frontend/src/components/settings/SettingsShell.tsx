import type { ReactNode } from 'react'
import { ToolShell } from '@/components/layout/ToolShell'
import { SettingsNav } from './SettingsNav'

interface SettingsShellProps {
  readonly children: ReactNode
}

/** All /settings/* routes: the settings navigation on the left, the page on the right. */
export function SettingsShell({ children }: SettingsShellProps) {
  return (
    <ToolShell testId="settings-shell" nav={<div className="max-h-64 overflow-y-auto md:max-h-none"><SettingsNav /></div>}>
      {children}
    </ToolShell>
  )
}
