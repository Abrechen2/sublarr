import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AdvancedSettingsProvider } from '@/contexts/AdvancedSettingsContext'
import { SecurityTab } from '../SecurityTab'

const toggleAuth = vi.fn().mockResolvedValue(undefined)
let enabled = false

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))
vi.mock('@/api/client', () => ({
  getAuthStatus: () => Promise.resolve({ configured: true, enabled, authenticated: true }),
  toggleAuth: (...args: unknown[]) => toggleAuth(...args),
  changePassword: vi.fn(),
}))
vi.mock('@/components/settings/FormGroup', () => ({ FormGroup: () => null }))
vi.mock('@/hooks/useApi', () => ({
  useConfig: () => ({ data: {} }),
  useUpdateConfig: () => ({ mutate: vi.fn() }),
}))

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <AdvancedSettingsProvider>
        <SecurityTab />
      </AdvancedSettingsProvider>
    </QueryClientProvider>,
  )
}

const loginSwitch = () => screen.getByRole('switch')

function fillPasswords(first: string, second: string) {
  fireEvent.change(screen.getByLabelText('security.new_password'), { target: { value: first } })
  fireEvent.change(screen.getByLabelText('security.confirm_new_password'), { target: { value: second } })
  fireEvent.click(screen.getByRole('button', { name: 'security_tab.enable_login' }))
}

describe('SecurityTab sign-in switch (#134)', () => {
  beforeEach(() => {
    toggleAuth.mockClear()
    enabled = false
  })

  it('asks for the password twice before switching sign-in on', async () => {
    renderTab()
    await waitFor(() => expect(loginSwitch()).toBeEnabled())
    fireEvent.click(loginSwitch())
    expect(toggleAuth).not.toHaveBeenCalled()

    fillPasswords('new-password-1', 'new-password-2')
    expect(screen.getByText('security_tab.pw_mismatch')).toBeInTheDocument()
    fillPasswords('short', 'short')
    expect(screen.getByText('security_tab.pw_too_short')).toBeInTheDocument()
    expect(toggleAuth).not.toHaveBeenCalled()

    fillPasswords('new-password-1', 'new-password-1')
    await waitFor(() => expect(toggleAuth).toHaveBeenCalledWith(true, 'new-password-1'))
  })

  it('closes the form when the switch goes back', async () => {
    renderTab()
    await waitFor(() => expect(loginSwitch()).toBeEnabled())
    fireEvent.click(loginSwitch())
    fireEvent.click(loginSwitch())
    expect(screen.queryByLabelText('security.new_password')).not.toBeInTheDocument()
    expect(toggleAuth).not.toHaveBeenCalled()
  })

  it('waits for the saved mode and clears pending passwords on cancel', async () => {
    renderTab()
    expect(loginSwitch()).toBeDisabled()
    await waitFor(() => expect(loginSwitch()).toBeEnabled())
    fireEvent.click(loginSwitch())
    fireEvent.change(screen.getByLabelText('security.new_password'), { target: { value: 'temporary' } })
    fireEvent.click(screen.getByRole('button', { name: 'common:actions.cancel' }))
    fireEvent.click(loginSwitch())
    expect(screen.getByLabelText('security.new_password')).toHaveValue('')
    expect(toggleAuth).not.toHaveBeenCalled()
  })

  it('asks for the current password before switching sign-in off', async () => {
    enabled = true
    renderTab()
    await waitFor(() => expect(loginSwitch()).toHaveAttribute('aria-checked', 'true'))
    fireEvent.click(loginSwitch())
    expect(toggleAuth).not.toHaveBeenCalled()

    fireEvent.change(screen.getByLabelText('security.current_password'), { target: { value: 'old-password' } })
    fireEvent.click(screen.getByRole('button', { name: 'security_tab.disable_login' }))
    await waitFor(() => expect(toggleAuth).toHaveBeenCalledWith(false, 'old-password'))
  })
})
