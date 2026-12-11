import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import Onboarding from '@/pages/Onboarding'
import * as api from '@/api/client'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: 'en' } }),
}))
vi.mock('@/components/onboarding/AutomationOverview', () => ({ AutomationOverview: () => null }))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))
// The setup-status hooks import from the domain modules, not the barrel.
vi.mock('@/api/health', async () => {
  const client = await import('@/api/client')
  return { getSetupStatus: client.getSetupStatus, completeSetup: client.completeSetup }
})
vi.mock('@/api/settings', async () => {
  const client = await import('@/api/client')
  return { getOnboardingStatus: client.getOnboardingStatus, testSonarrInstance: vi.fn(), testRadarrInstance: vi.fn(), testApiKey: vi.fn() }
})
vi.mock('@/api/client', () => ({
  updateConfig: vi.fn(),
  getConfig: vi.fn(),
  completeOnboarding: vi.fn(),
  getOnboardingStatus: vi.fn(),
  getSetupStatus: vi.fn(),
  completeSetup: vi.fn(),
  getBackends: vi.fn(),
  getBackendConfig: vi.fn(),
  saveBackendConfig: vi.fn(),
  testBackend: vi.fn(),
  getMediaServerTypes: vi.fn(),
  saveMediaServerInstances: vi.fn(),
  testMediaServer: vi.fn(),
  saveWatchedFolder: vi.fn(),
  triggerStandaloneScan: vi.fn(),
  refreshWanted: vi.fn(),
  getScoringPreset: vi.fn(),
  importScoringPreset: vi.fn(),
  getMediaServerInstances: vi.fn(),
  getLanguageProfiles: vi.fn(),
  updateLanguageProfile: vi.fn(),
}))

const field = (key: string, type: string, required: boolean, value = '') => ({
  key, label: `${key}-label`, type, required, default: value,
})
const BACKENDS = [
  { name: 'ollama', display_name: 'Ollama (Local LLM)', is_local: true, configured: true,
    config_fields: [field('url', 'text', true, 'http://localhost:11434'), field('model', 'text', true, 'qwen')] },
  { name: 'deepl', display_name: 'DeepL', is_local: false, configured: false,
    config_fields: [field('api_key', 'password', true)] },
]

const BENCHMARK = { cpu_count: 8, ram_gb: 16, recommended_profile: 'aggressive' as const }

function setupStatus(saved: string | null) {
  return { wizard_completed: saved !== null, scheduler_profile: saved, benchmark: BENCHMARK }
}

function mount({ fresh = true }: { fresh?: boolean } = {}) {
  vi.mocked(api.getOnboardingStatus).mockResolvedValue({
    completed: !fresh, has_sonarr: !fresh, has_radarr: false, has_ollama: false, has_providers: false,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: 0 } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter><Onboarding /></MemoryRouter>
    </QueryClientProvider>,
  )
}

const heading = () => screen.getByRole('heading', { level: 2 }).textContent
const next = () => screen.getByRole('button', { name: /navigation\.(next|skip|save_next)$/ })

async function walkTo(step: string) {
  fireEvent.click(screen.getByText('mode_step.arr_title'))
  await walkOn(step)
}

async function walkOn(step: string) {
  for (let i = 0; i < 12 && heading() !== `steps.${step}`; i++) {
    const before = heading()
    if (before === 'steps.library') fireEvent.click(screen.getByTestId('library-type-mixed'))
    await waitFor(() => expect(next()).toBeEnabled())
    fireEvent.click(next())
    await waitFor(() => expect(heading()).not.toBe(before))
  }
  expect(heading()).toBe(`steps.${step}`)
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  vi.mocked(api.updateConfig).mockResolvedValue({} as never)
  vi.mocked(api.getConfig).mockResolvedValue({ translation_enabled: false })
  vi.mocked(api.getSetupStatus).mockResolvedValue(setupStatus(null))
  vi.mocked(api.completeSetup).mockResolvedValue({ ok: true, profile: 'light', applied: {} })
  vi.mocked(api.getBackends).mockResolvedValue({ backends: BACKENDS as never })
  vi.mocked(api.getBackendConfig).mockResolvedValue({})
  vi.mocked(api.saveBackendConfig).mockResolvedValue()
  vi.mocked(api.testBackend).mockResolvedValue({ healthy: true, message: 'ok' })
  vi.mocked(api.getMediaServerTypes).mockResolvedValue([])
  vi.mocked(api.getMediaServerInstances).mockResolvedValue([])
  vi.mocked(api.getLanguageProfiles).mockResolvedValue([])
})

describe('leaving the wizard', () => {
  it('offers no way out on a first run', async () => {
    mount()
    await waitFor(() => expect(api.getOnboardingStatus).toHaveBeenCalled())
    expect(screen.queryByText('navigation.skip_setup')).toBeNull()
    expect(screen.queryByText('navigation.cancel')).toBeNull()
  })

  it('keeps a cancel button on a re-run', async () => {
    mount({ fresh: false })
    expect(await screen.findByText('navigation.cancel')).toBeInTheDocument()
  })
})

describe('translation step', () => {
  it('is off by default and saves it as off', async () => {
    mount()
    await walkTo('translation')
    await waitFor(() => expect(next()).toBeEnabled())
    expect(screen.getByRole('radio', { name: /translation_step\.no/ })).toBeChecked()

    fireEvent.click(next())

    await waitFor(() => expect(heading()).toBe('steps.mediaservers'))
    expect(api.updateConfig).toHaveBeenCalledWith({ translation_enabled: 'false' })
    expect(api.saveBackendConfig).not.toHaveBeenCalled()
  })

  it('offers the registered backends grouped, saves the fields and the default', async () => {
    mount()
    await walkTo('translation')
    fireEvent.click(await screen.findByRole('radio', { name: /translation_step\.yes/ }))
    expect(screen.getByText('translation_step.local')).toBeInTheDocument()
    expect(screen.getByText('translation_step.cloud')).toBeInTheDocument()
    expect(next()).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: 'DeepL' }))
    expect(screen.getByText('translation_step.cloud_warning')).toBeInTheDocument()
    expect(next()).toBeDisabled()
    fireEvent.change(await screen.findByLabelText(/api_key-label/), { target: { value: 'k-1' } })
    fireEvent.click(screen.getByRole('button', { name: 'translation_step.test_connection' }))
    await waitFor(() => expect(api.testBackend).toHaveBeenCalledWith('deepl', undefined))
    fireEvent.click(next())

    await waitFor(() => expect(heading()).toBe('steps.mediaservers'))
    expect(api.saveBackendConfig).toHaveBeenCalledWith('deepl', { api_key: 'k-1' })
    expect(api.updateConfig).toHaveBeenCalledWith({
      translation_enabled: 'true', translation_default_backend: 'deepl',
    })
  })

  it('keeps a saved setup untouched on a re-run, never sending the mask back', async () => {
    vi.mocked(api.getConfig).mockResolvedValue({ translation_enabled: true, translation_default_backend: 'deepl' })
    vi.mocked(api.getBackendConfig).mockResolvedValue({ api_key: '***' })
    mount({ fresh: false })
    await walkTo('translation')
    await waitFor(() => expect(next()).toBeEnabled())
    fireEvent.click(next())

    await waitFor(() => expect(heading()).toBe('steps.mediaservers'))
    expect(api.saveBackendConfig).not.toHaveBeenCalled()
  })
})

describe('performance step', () => {
  it('stays on the step when applying the profile fails', async () => {
    vi.mocked(api.completeSetup).mockRejectedValue(new Error('boom'))
    mount()
    await walkTo('performance')
    await waitFor(() => expect(next()).toBeEnabled())
    fireEvent.click(next())

    await waitFor(() => expect(api.completeSetup).toHaveBeenCalledWith('aggressive'))
    await waitFor(() => expect(next()).toBeEnabled())
    expect(heading()).toBe('steps.performance')
  })

  it('preselects the saved profile and does not write it again', async () => {
    vi.mocked(api.getSetupStatus).mockResolvedValue(setupStatus('light'))
    mount({ fresh: false })
    await walkTo('performance')
    await waitFor(() => expect(screen.getByTestId('perf-profile-light')).toHaveAttribute('aria-pressed', 'true'))
    fireEvent.click(next())

    await waitFor(() => expect(heading()).toBe('steps.scan'))
    expect(api.completeSetup).not.toHaveBeenCalled()
  })

  it('writes a picked card', async () => {
    vi.mocked(api.getSetupStatus).mockResolvedValue(setupStatus('light'))
    mount({ fresh: false })
    await walkTo('performance')
    fireEvent.click(await screen.findByTestId('perf-profile-balanced'))
    fireEvent.click(next())

    await waitFor(() => expect(api.completeSetup).toHaveBeenCalledWith('balanced'))
  })
})

describe('last step', () => {
  it('summarises the setup with a way back to each step', async () => {
    mount()
    await walkTo('scan')

    for (const id of ['mode', 'language', 'providers', 'automation', 'translation', 'performance']) {
      expect(screen.getByTestId(`summary-${id}`)).toBeInTheDocument()
    }
    expect(screen.getByText('summary.next_title')).toBeInTheDocument()

    fireEvent.click(screen.getByTestId('summary-edit-translation'))
    expect(heading()).toBe('steps.translation')
  })
})

const SAVED_CONFIG = {
  translation_enabled: false,
  sonarr_url: 'http://sonarr:8989',
  sonarr_api_key: '***configured***',
  opensubtitles_api_key: '***configured***',
  target_language: 'fr',
  target_language_name: 'French',
  source_language: 'ja',
  source_language_name: 'Japanese',
  wanted_search_interval_hours: 12,
  upgrade_enabled: false,
}

describe('re-running the wizard', () => {
  beforeEach(() => {
    vi.mocked(api.getConfig).mockResolvedValue(SAVED_CONFIG)
    vi.mocked(api.getSetupStatus).mockResolvedValue(setupStatus('light'))
  })

  it('shows the saved values and writes nothing the user did not touch', async () => {
    vi.mocked(api.getMediaServerInstances).mockResolvedValue([{ type: 'plex', name: 'Plex', enabled: true }])
    mount({ fresh: false })
    await walkTo('scan')

    // Only the translation step writes, and it writes what is saved already.
    expect(vi.mocked(api.updateConfig).mock.calls).toEqual([[{ translation_enabled: 'false' }]])
    expect(api.saveMediaServerInstances).not.toHaveBeenCalled()
    expect(api.importScoringPreset).not.toHaveBeenCalled()
    expect(screen.getByTestId('summary-language').textContent).toContain('language_names.fr')
    expect(screen.getByTestId('summary-providers').textContent).toContain('OpenSubtitles')
  })

  it('writes only the value the user changed', async () => {
    mount({ fresh: false })
    await walkTo('automation')
    await waitFor(() => expect(screen.getByRole('combobox')).toHaveValue('12'))
    expect(screen.getByLabelText('automation_step.upgrade_label')).not.toBeChecked()
    fireEvent.click(screen.getByLabelText('automation_step.upgrade_label'))
    fireEvent.click(next())

    await waitFor(() => expect(heading()).toBe('steps.translation'))
    expect(api.updateConfig).toHaveBeenCalledWith({ upgrade_enabled: 'true' })
  })

  it('offers an interval the list does not have', async () => {
    vi.mocked(api.getConfig).mockResolvedValue({ ...SAVED_CONFIG, wanted_search_interval_hours: 8 })
    mount({ fresh: false })
    await walkTo('automation')
    await waitFor(() => expect(screen.getByRole('combobox')).toHaveValue('8'))
  })
})

describe('default profile with its own translation backend', () => {
  const profile = (backend: string) => ({ id: 3, name: 'Standard', is_default: true, translation_backend: backend })

  async function chooseDeepl() {
    mount()
    await walkTo('translation')
    fireEvent.click(await screen.findByRole('radio', { name: /translation_step\.yes/ }))
    fireEvent.click(screen.getByRole('button', { name: 'DeepL' }))
    fireEvent.change(await screen.findByLabelText(/api_key-label/), { target: { value: 'k' } })
    await walkOn('scan')
  }

  it('is left alone and shown, until the user switches it over', async () => {
    vi.mocked(api.getLanguageProfiles).mockResolvedValue([profile('ollama')] as never)
    await chooseDeepl()

    const button = await screen.findByRole('button', { name: 'summary.use_backend' })
    expect(screen.getByText('summary.profile_backend')).toBeInTheDocument()
    expect(api.updateLanguageProfile).not.toHaveBeenCalled()

    vi.mocked(api.getLanguageProfiles).mockResolvedValue([profile('')] as never)
    fireEvent.click(button)

    await waitFor(() => expect(api.updateLanguageProfile).toHaveBeenCalledWith(3, { translation_backend: '', fallback_chain: [] }))
    await waitFor(() => expect(screen.queryByText('summary.profile_backend')).toBeNull())
  })

  it('says nothing when the profile inherits the default', async () => {
    vi.mocked(api.getLanguageProfiles).mockResolvedValue([profile('')] as never)
    await chooseDeepl()
    expect(screen.queryByText('summary.profile_backend')).toBeNull()
  })
})
