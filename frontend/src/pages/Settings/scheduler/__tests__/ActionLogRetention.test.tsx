import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { AdvancedSettingsProvider } from '@/contexts/AdvancedSettingsContext'

const mutate = vi.fn()

vi.mock('@/hooks/useApi', () => ({
  useConfig: () => ({ data: { activity_log_retention_days: 90 } }),
  useUpdateConfig: () => ({ mutate }),
}))

vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

import { ActionLogRetention } from '../ActionLogRetention'

describe('ActionLogRetention', () => {
  it('shows the saved retention and saves a new value on blur', () => {
    render(
      <AdvancedSettingsProvider>
        <ActionLogRetention />
      </AdvancedSettingsProvider>,
    )
    const input = screen.getByTestId('activity-log-retention-days') as HTMLInputElement
    expect(input.value).toBe('90')
    fireEvent.change(input, { target: { value: '0' } })
    fireEvent.blur(input)
    expect(mutate).toHaveBeenCalledWith({ activity_log_retention_days: '0' }, expect.anything())
  })
})
