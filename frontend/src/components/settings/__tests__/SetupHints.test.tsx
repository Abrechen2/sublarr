import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import type { SetupHint } from '@/api/system/setupHints'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

const setDismissed = vi.fn()
let state: { hints: SetupHint[]; count: number }

vi.mock('@/hooks/useSetupHints', () => ({
  useSetupHints: () => ({ ...state, isLoading: false, isError: false, setDismissed }),
}))

import { SetupHintsSection } from '../SetupHintsSection'
import { SetupHintBadge } from '../SetupHintBadge'

const hint = (over: Partial<SetupHint>): SetupHint => ({
  id: 'translation',
  severity: 'recommended',
  path: '/settings/translation',
  field: null,
  risk_keys: [],
  warnings: [],
  params: {},
  dismissed: false,
  ...over,
})

function renderSection() {
  return render(
    <MemoryRouter>
      <SetupHintsSection />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  setDismissed.mockClear()
  sessionStorage.clear()
  state = {
    count: 2,
    hints: [
      hint({ id: 'provider', severity: 'required', path: '/settings/providers' }),
      hint({
        id: 'auto_sync',
        path: '/settings/automation/post-processing',
        field: 'auto_sync_after_download',
        risk_keys: ['auto_sync_after_download'],
      }),
      hint({ id: 'audio_cleanup', dismissed: true }),
    ],
  }
})

describe('SetupHintsSection', () => {
  it('links each hint to the page that configures it', () => {
    renderSection()
    expect(screen.getByTestId('setup-hint-action-provider')).toHaveAttribute(
      'href',
      '/settings/providers',
    )
  })

  it('offers hide for recommended hints only', () => {
    renderSection()
    expect(screen.queryByTestId('setup-hint-hide-provider')).toBeNull()
    fireEvent.click(screen.getByTestId('setup-hint-hide-auto_sync'))
    expect(setDismissed).toHaveBeenCalledWith({ id: 'auto_sync', dismissed: true })
  })

  it('marks a failing job as a problem under one shared text, without hide', () => {
    state.hints = [hint({ id: 'job_failed_dubtitle_scan', severity: 'problem', params: { name: 'dubtitle_scan' } })]
    renderSection()
    expect(screen.getByText('setup_hints.problem')).toBeInTheDocument()
    expect(screen.getByText('setup_hints.items.job_failed.title')).toBeInTheDocument()
    expect(screen.queryByTestId('setup-hint-hide-job_failed_dubtitle_scan')).toBeNull()
  })

  it('shows the risk warning of the confirmation dialog and no switch', () => {
    renderSection()
    const card = screen.getByTestId('setup-hint-auto_sync')
    expect(card).toHaveTextContent('danger.warning')
    expect(card).toHaveTextContent('danger.settings.auto_sync_after_download.what')
    expect(card).toHaveTextContent('danger.retention')
    expect(screen.queryByRole('switch')).toBeNull()
    expect(screen.queryByRole('checkbox')).toBeNull()
    fireEvent.click(screen.getByTestId('setup-hint-action-auto_sync'))
    expect(sessionStorage.getItem('highlight-setting')).toBe('auto_sync_after_download')
  })

  it('keeps hidden hints reachable and shows them again', () => {
    renderSection()
    expect(screen.queryByTestId('setup-hint-audio_cleanup')).toBeNull()
    fireEvent.click(screen.getByTestId('setup-hints-show-hidden'))
    fireEvent.click(screen.getByTestId('setup-hint-restore-audio_cleanup'))
    expect(setDismissed).toHaveBeenCalledWith({ id: 'audio_cleanup', dismissed: false })
  })

  it('says so when nothing is open', () => {
    state = { hints: [], count: 0 }
    renderSection()
    expect(screen.getByText('setup_hints.all_done')).toBeInTheDocument()
  })
})

describe('SetupHintBadge', () => {
  it('shows the count', () => {
    render(<SetupHintBadge testId="badge" />)
    expect(screen.getByTestId('badge')).toHaveTextContent('2')
  })

  it('renders nothing without open hints', () => {
    state = { hints: [], count: 0 }
    render(<SetupHintBadge testId="badge" />)
    expect(screen.queryByTestId('badge')).toBeNull()
  })
})
