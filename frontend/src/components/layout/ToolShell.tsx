import type { ReactNode } from 'react'

interface ToolShellProps {
  /** The second navigation, shown next to the main sidebar. */
  readonly nav: ReactNode
  readonly children: ReactNode
  readonly testId: string
}

/**
 * Two-column layout shared by the settings and the repair tools:
 * left = a persistent secondary navigation, right = the page.
 */
export function ToolShell({ nav, children, testId }: ToolShellProps) {
  return (
    <div
      data-testid={testId}
      className="flex flex-col md:flex-row md:items-start gap-4 md:gap-6 w-full"
    >
      {/* Full-width block on phones, sticky column from md up */}
      <div className="w-full md:w-auto md:max-h-screen md:overflow-y-auto md:sticky md:top-0">
        {nav}
      </div>
      <div
        className="hidden md:block"
        style={{
          width: 1,
          minHeight: '100%',
          background: 'var(--border)',
          flexShrink: 0,
          alignSelf: 'stretch',
        }}
      />
      <div className="flex-1 min-w-0 pb-10">{children}</div>
    </div>
  )
}
