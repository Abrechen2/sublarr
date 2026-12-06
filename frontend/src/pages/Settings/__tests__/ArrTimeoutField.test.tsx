/**
 * ArrTimeoutField — the request timeout for Sonarr and Radarr (setting arr_request_timeout).
 * A slow Sonarr (16-18 s answers) hit the fixed 15 s limit on every call.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ArrTimeoutField } from '../connections/ConnectionsMediaServers'

const mutate = vi.fn()
let stored: unknown = 15

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback ?? key }),
}))

vi.mock('@/hooks/useApi', () => ({
  useConfig: () => ({ data: { arr_request_timeout: stored } }),
  useUpdateConfig: () => ({ mutate, isPending: false }),
  useTestSonarrInstance: () => ({ mutate: vi.fn() }),
  useTestRadarrInstance: () => ({ mutate: vi.fn() }),
}))

vi.mock('@/hooks/useSystemApi', () => ({
  useStandaloneStatus: () => ({ data: undefined }),
  useTriggerStandaloneScan: () => ({ mutate: vi.fn() }),
}))

vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

describe('ArrTimeoutField', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stored = 15
  })

  it('shows the stored value', () => {
    stored = 45
    render(<ArrTimeoutField />)
    expect(screen.getByTestId('arr-timeout-input')).toHaveValue(45)
  })

  it('saves a new value as a number when the field loses focus', () => {
    render(<ArrTimeoutField />)
    const input = screen.getByTestId('arr-timeout-input')
    fireEvent.change(input, { target: { value: '60' } })
    fireEvent.blur(input)
    expect(mutate).toHaveBeenCalledWith({ arr_request_timeout: 60 }, expect.any(Object))
  })

  it('does not save an unchanged value', () => {
    render(<ArrTimeoutField />)
    fireEvent.blur(screen.getByTestId('arr-timeout-input'))
    expect(mutate).not.toHaveBeenCalled()
  })

  it.each(['0', '301', ''])('does not save %j and flags it', (bad) => {
    render(<ArrTimeoutField />)
    const input = screen.getByTestId('arr-timeout-input')
    fireEvent.change(input, { target: { value: bad } })
    fireEvent.blur(input)
    expect(mutate).not.toHaveBeenCalled()
    expect(input).toHaveAttribute('aria-invalid', 'true')
  })
})
