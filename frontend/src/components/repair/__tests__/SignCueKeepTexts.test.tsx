import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { SignCueAutomation } from '../SignCueAutomation'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))
vi.mock('@/api/system/repair', () => ({ getSignCues: vi.fn().mockResolvedValue({ findings: [] }) }))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

let config: Record<string, unknown> = {}
const mutate = vi.fn()
vi.mock('@/hooks/useApi', () => ({
  useConfig: () => ({ data: config }),
  useUpdateConfig: () => ({ mutate, isPending: false }),
}))

describe('SignCueAutomation', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    config = {}
  })

  it('is off by default and asks before it is switched on', () => {
    render(<SignCueAutomation />)
    expect(screen.getByTestId('sign-cue-auto')).not.toBeChecked()
    fireEvent.click(screen.getByTestId('sign-cue-auto'))
    expect(mutate).not.toHaveBeenCalled()
    expect(screen.getByRole('alertdialog')).toBeTruthy()
    expect((screen.getByText('danger.enable') as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('checkbox', { name: 'danger.understood' }))
    fireEvent.click(screen.getByText('danger.enable'))
    expect(mutate).toHaveBeenCalledWith({ sign_cue_auto_clean: true }, expect.anything())
  })

  it('stays off when the dialog is cancelled', () => {
    render(<SignCueAutomation />)
    fireEvent.click(screen.getByTestId('sign-cue-auto'))
    fireEvent.click(screen.getByText('danger.cancel'))
    expect(mutate).not.toHaveBeenCalled()
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it('switches off without asking', () => {
    config = { sign_cue_auto_clean: true }
    render(<SignCueAutomation />)
    fireEvent.click(screen.getByTestId('sign-cue-auto'))
    expect(mutate).toHaveBeenCalledWith({ sign_cue_auto_clean: false }, expect.anything())
  })

  it('saves the keep list when the field loses focus', () => {
    render(<SignCueAutomation />)
    const box = screen.getByTestId('sign-cue-keep')
    fireEvent.change(box, { target: { value: 'Sakai\nItem-Box' } })
    fireEvent.blur(box)
    expect(mutate).toHaveBeenCalledWith({ sign_cue_keep_texts: 'Sakai\nItem-Box' }, expect.anything())
  })
})
