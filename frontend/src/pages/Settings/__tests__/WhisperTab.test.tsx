import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, renderHook, screen } from '@testing-library/react'
import { AdvancedSettingsProvider } from '@/contexts/AdvancedSettingsContext'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useSaveWhisperConfig } from '@/hooks/useTranslationApi'
import { WhisperTab } from '../WhisperTab'

vi.mock('@/api/client', () => ({ saveWhisperConfig: async () => ({ success: true }) }))
const save = vi.fn()
const config = vi.fn()
let backendNames: string[]
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))
vi.mock('@/hooks/useApi', () => ({
  useWhisperConfig: () => config(),
  useSaveWhisperConfig: () => ({ mutate: save, isPending: false }),
  useWhisperStats: () => ({}),
  useWhisperBackends: () => ({
    data: { backends: backendNames.map(name =>
      ({ name, display_name: name, config_fields: [], configured: true })) },
  }),
  useWhisperBackendConfig: () => ({}),
  useSaveWhisperBackendConfig: () => ({}),
  useTestWhisperBackend: () => ({}),
}))
const current = {
  whisper_enabled: true, whisper_backend: 'subgen', whisper_fallback_min_score: 72,
  max_concurrent_whisper: 1, whisper_auto_fallback: false,
}
const view = () => <AdvancedSettingsProvider><WhisperTab /></AdvancedSettingsProvider>
const automation = () => screen.getByRole('switch', { name: 'whisper_tab.auto_fallback' })
const score = () => screen.getByRole('spinbutton', { name: 'whisper_tab.fallback_min_score' })
const submit = () => screen.getByText('whisper_tab.save_config')

describe('Whisper settings', () => {
  beforeEach(() => {
    backendNames = ['subgen', 'faster_whisper']
    save.mockReset()
    config.mockReturnValue({ data: current })
  })

  it('explains a missing local runtime without selecting a remote service', () => {
    backendNames = ['subgen']
    config.mockReturnValue({ data: { ...current, whisper_backend: 'faster_whisper' } })
    render(view())
    expect(screen.getByText('whisper_tab.local_missing')).toBeInTheDocument()
    expect(screen.getByLabelText('whisper_tab.active_backend')).toHaveValue('')
    expect(automation()).toBeDisabled()
    expect(save).not.toHaveBeenCalled()
  })

  it('requires an explicit opt-in and explains where remote audio goes', () => {
    render(view())
    expect(automation()).not.toBeChecked()
    expect(score()).toBeDisabled()
    expect(screen.getByText('whisper_tab.audio_remote')).toBeInTheDocument()
    fireEvent.click(automation())
    expect(score()).toHaveValue(72)
    fireEvent.change(score(), { target: { value: '88' } })
    fireEvent.click(submit())
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ whisper_auto_fallback: true, whisper_fallback_min_score: 88 }),
      expect.any(Object),
    )
  })

  it('preserves edits on refetch, revokes automatic use on backend change and respects the master switch', () => {
    const page = render(view())
    fireEvent.click(automation())
    config.mockReturnValue({ data: { ...current, max_concurrent_whisper: 2 } })
    page.rerender(view())
    expect(automation()).toBeChecked()
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'faster_whisper' } })
    expect(automation()).not.toBeChecked()
    expect(screen.getByText('whisper_tab.audio_local')).toBeInTheDocument()
    expect(automation()).toBeDisabled()
    expect(screen.getByText('whisper_tab.save_backend_first')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('switch', { name: 'whisper_tab.enable_whisper' }))
    expect(automation()).toBeDisabled()
    expect(automation()).not.toBeChecked()
    fireEvent.click(submit())
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ whisper_enabled: false, whisper_auto_fallback: false }),
      expect.any(Object),
    )
  })

  it('refreshes both settings and Studio availability after a save', async () => {
    const client = new QueryClient()
    client.setQueryData(['studio', 'models'], { whisper_enabled: false })
    client.setQueryData(['whisper-config'], current)
    const { result } = renderHook(() => useSaveWhisperConfig(), {
      wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    })
    await result.current.mutateAsync({ whisper_enabled: true })
    expect(client.getQueryState(['whisper-config'])?.isInvalidated).toBe(true)
    expect(client.getQueryState(['studio', 'models'])?.isInvalidated).toBe(true)
    client.clear()
  })

  it('does not silently save defaults when settings could not load', () => {
    config.mockReturnValue({ isError: true })
    render(view())
    expect(screen.getByRole('alert')).toHaveTextContent('whisper_tab.load_failed')
    expect(screen.queryByText('whisper_tab.save_config')).not.toBeInTheDocument()
  })
})
