import { type ReactNode, useState } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '@/i18n'
import { AdvancedSettingsProvider } from '@/contexts/AdvancedSettingsContext'
import { FormGroup } from '@/components/settings/FormGroup'
import { SettingRow } from '@/components/shared/SettingRow'
import { Toggle } from '@/components/shared/Toggle'
import { InteractiveSearchModal } from '@/components/wanted/InteractiveSearchModal'
import { TrackBar } from '@/pages/Studio/TrackBar'
import { SubtitleAutomationPage } from '@/pages/Settings/SubtitleAutomationPage'
import { AutomationPostProcessingPage } from '@/pages/Settings/AutomationPostProcessingPage'
import { PostProcessingTab } from '@/pages/Settings/PostProcessingTab'
import { SystemHooksPage } from '@/pages/Settings/SystemHooksPage'
import { HooksPage } from '@/pages/Settings/HooksPage'
import { EventsHooksTab } from '@/pages/Settings/EventsHooksTabContent'
import { StandaloneFolderManager } from '@/pages/Settings/connections/StandaloneFolderManager'
import { DefaultBackendSection } from '@/pages/Settings/translation/DefaultBackendSection'

vi.mock('@/hooks/useApi', () => ({
  useConfig: () => ({ data: { auto_translate_source_languages: ['en', 'ja'] } }),
  useUpdateConfig: () => ({ mutate: vi.fn() }),
  useBackends: () => ({ data: { backends: [] } }),
  useSearchInteractive: () => ({ data: { results: [] } }),
  useSearchInteractiveEpisode: () => ({}),
  useDownloadSpecific: () => ({}),
  useDownloadSpecificEpisode: () => ({}),
  useEventCatalog: () => ({ data: [] }),
  useHookConfigs: () => ({ data: [{ id: 1, name: 'Notify', enabled: true }] }),
  useWebhookConfigs: () => ({
    data: [{ id: 2, name: 'Report', url: 'https://example.org', enabled: false }],
  }),
  useHookLogs: () => ({ data: [] }),
  useCreateHook: () => ({}),
  useUpdateHook: () => ({}),
  useDeleteHook: () => ({}),
  useTestHook: () => ({}),
  useCreateWebhook: () => ({}),
  useUpdateWebhook: () => ({}),
  useDeleteWebhook: () => ({}),
  useTestWebhook: () => ({}),
  useClearHookLogs: () => ({}),
  useWatchedFolders: () => ({
    data: [{ id: 1, label: 'Series', path: '/media/tv', media_type: 'tv', enabled: true }],
  }),
  useSaveWatchedFolder: () => ({}),
  useDeleteWatchedFolder: () => ({}),
  useTriggerStandaloneFolderScan: () => ({}),
  useStandaloneStatus: () => ({ data: {} }),
}))
vi.mock('@/hooks/useSystemApi', () => ({
  useConfig: () => ({ data: {} }),
  useUpdateConfig: () => ({ mutate: vi.fn() }),
}))
vi.mock('@/hooks/useWantedApi', () => ({
  useAutomationStatus: () => ({}),
  useRunAutomationNow: () => ({}),
}))
vi.mock('@/hooks/system/core', () => ({ useSupportedLanguages: () => ({ data: [] }) }))
vi.mock('@/pages/Settings/connections/WebhooksSection', () => ({ WebhooksSection: () => null }))
vi.mock('@/hooks/useIntegrationApi', () => ({
  useHookConfigs: () => ({
    data: [{ id: 1, name: 'Notify', event_name: 'subtitle_found', script_path: 'notify.sh' }],
  }),
  useEventCatalog: () => ({ data: [{ name: 'subtitle_found' }, { name: 'download' }] }),
  useHookLogs: () => ({ data: [] }),
  useCreateHook: () => ({}),
  useUpdateHook: () => ({}),
  useDeleteHook: () => ({}),
  useTestHook: () => ({}),
  useClearHookLogs: () => ({}),
}))

function mount(content: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
  client.setQueryData(['post-processing', 'ops'], [{ op_id: 'webhook', label: 'Webhook' }])
  client.setQueryData(['post-processing', 'config'], {
    after_download: ['webhook'],
    after_translate: ['webhook'],
    after_sync: [],
  })
  client.setQueryData(['post-processing', 'op-config', 'webhook'], {
    schema: [{ key: 'url', label: 'URL', type: 'text' }],
    values: {},
  })
  render(
    <QueryClientProvider client={client}>
      <AdvancedSettingsProvider>
        <MemoryRouter>{content}</MemoryRouter>
      </AdvancedSettingsProvider>
    </QueryClientProvider>
  )
}

function expectNamedControls() {
  const controls = document.querySelectorAll(
    'button, select, input:not([type="hidden"]), textarea, [role="switch"]'
  )
  expect(controls.length).toBeGreaterThan(0)
  for (const control of controls)
    expect(control, control.getAttribute('data-testid') ?? control.tagName).toHaveAccessibleName(
      /\S/
    )
}

function SwitchRow({ name }: { name: string }) {
  const [checked, setChecked] = useState(false)
  return (
    <SettingRow label={name}>
      <Toggle checked={checked} onChange={setChecked} />
    </SettingRow>
  )
}

afterAll(async () => {
  await i18n.changeLanguage('en')
})

describe.each(['de', 'en'])('accessible controls (%s)', (language) => {
  beforeEach(async () => {
    await i18n.changeLanguage(language)
  })

  it('links each switch to its own visible label and exposes keyboard changes', async () => {
    const user = userEvent.setup()
    const name = i18n.t('common:studio.enable')
    mount(
      <>
        <SwitchRow name={name} />
        <SwitchRow name={name} />
      </>
    )
    const switches = screen.getAllByRole('switch', { name, checked: false })
    expect(switches).toHaveLength(2)
    switches.forEach((control, index) => {
      expect(document.getElementById(control.getAttribute('aria-labelledby')!)).toBe(
        screen.getAllByText(name)[index]
      )
    })
    await user.tab()
    expect(switches[0]).toHaveFocus()
    await user.keyboard(' ')
    expect(switches[0]).toBeChecked()
    expect(switches[1]).not.toBeChecked()
  })

  it('activates the correct switch through its native label', async () => {
    const user = userEvent.setup()
    const change = vi.fn()
    const name = i18n.t('common:studio.enable')
    mount(
      <FormGroup label={name} htmlFor="studio-toggle">
        <Toggle checked={false} onChange={change} />
      </FormGroup>
    )
    await user.click(screen.getByText(name))
    expect(change).toHaveBeenCalledExactlyOnceWith(true)
  })

  it('names automation controls, including disabled switches and nested fields', () => {
    mount(<SubtitleAutomationPage />)
    expect(screen.getAllByRole('combobox')).toHaveLength(3)
    expect(
      screen.getByRole('switch', {
        name: i18n.t('settings:subtitle_automation_page.cleanup.keep_forced'),
      })
    ).toBeDisabled()
    expectNamedControls()
  })

  it('connects post-processing labels to their controls, including guarded switches', () => {
    mount(<AutomationPostProcessingPage />)
    for (const label of document.querySelectorAll('label[for]')) {
      expect(label).toHaveProperty('control', expect.any(HTMLElement))
    }
    expectNamedControls()
  })

  it('uses the translated trigger in each pipeline selector and distinguishes repeated forms', async () => {
    const user = userEvent.setup()
    mount(<PostProcessingTab />)
    const selectors = screen.getAllByRole('combobox')
    for (const button of screen.getAllByRole('button', { expanded: false }))
      await user.click(button)
    expect(screen.getAllByRole('textbox', { name: 'URL' })).toHaveLength(2)
    const triggers = ['after_download', 'after_translate', 'after_sync']
    triggers.forEach((trigger, index) => {
      expect(selectors[index]).toHaveAccessibleName(
        i18n.t('common:texts.postProcessingTab.addOpTo', {
          trigger: i18n.t(`common:post_processing_tab.trigger.${trigger}`),
        })
      )
    })
    expectNamedControls()
  })

  it.each([
    ['system', SystemHooksPage],
    ['legacy', HooksPage],
  ] as const)('names hook actions and connects each dialog label (%s)', async (_, Page) => {
    const user = userEvent.setup()
    mount(<Page />)
    await user.click(screen.getByTestId('edit-hook-1'))
    const dialog = within(screen.getByRole('dialog'))
    const event = dialog.getByLabelText(i18n.t('settings:system_hooks_page.form.event'))
    await user.selectOptions(event, 'download')
    expect(event).toHaveValue('download')
    expect(screen.getByTestId('edit-hook-1')).toHaveAccessibleName(/Notify/)
    expectNamedControls()
  })

  it('names the switches and fields in both notification hook forms', async () => {
    const user = userEvent.setup()
    mount(<EventsHooksTab />)
    for (const key of ['add_hook', 'add_webhook']) {
      await user.click(
        screen.getByRole('button', { name: i18n.t(`settings:events_hooks_page.${key}`) })
      )
    }
    expect(screen.getByRole('switch', { name: /Notify/ })).toBeChecked()
    expect(screen.getByRole('switch', { name: /Report/ })).not.toBeChecked()
    expectNamedControls()
  })

  it('identifies watched-folder controls when editing and adding a folder', async () => {
    const user = userEvent.setup()
    mount(<StandaloneFolderManager />)
    await user.click(screen.getByTitle(i18n.t('settings:library_sources_tab.edit_folder')))
    await user.click(screen.getByText(i18n.t('settings:library_sources.add_folder')))
    expect(screen.getAllByRole('combobox')).toHaveLength(2)
    expectNamedControls()
  })

  it('preserves explicit names for fields and switches', () => {
    mount(
      <>
        <SettingRow label="Group">
          <Toggle label="Override" checked onChange={vi.fn()} />
        </SettingRow>
        <SettingRow label="Group">
          <select aria-label="Custom" />
        </SettingRow>
        <SettingRow label="Group">
          <input aria-labelledby="external" />
        </SettingRow>
        <span id="external">External</span>
      </>
    )
    expect(screen.getByRole('switch')).toHaveAccessibleName('Override')
    expect(screen.getByRole('combobox')).toHaveAccessibleName('Custom')
    expect(screen.getByRole('textbox')).toHaveAccessibleName('External')
  })

  it('names the three wanted search filters and the icon buttons', () => {
    mount(
      <InteractiveSearchModal
        open
        itemId={1}
        itemTitle="Episode"
        onClose={vi.fn()}
        onDownloaded={vi.fn()}
      />
    )
    expect(screen.getAllByRole('combobox')).toHaveLength(3)
    expectNamedControls()
  })

  it('distinguishes the default and fallback translation backends', () => {
    mount(<DefaultBackendSection />)
    for (const key of ['primary', 'fallback']) {
      expect(screen.getByTestId(`default-backend-${key}`)).toHaveAccessibleName(
        i18n.t(`settings:translation_backends.default_backend_${key}`)
      )
    }
    expectNamedControls()
  })

  it('names Studio track controls and allows keyboard navigation to direction', async () => {
    const user = userEvent.setup()
    const cue = { start: 0, end: 1000, text: 'Hello' }
    const doc = { cues: [cue], newline: '\n' }
    mount(
      <TrackBar
        book={{
          active: 0,
          glossary: '',
          tracks: [{ id: 'one', doc, index: 0, format: 'srt', lang: 'en', role: 'dialog' }],
        }}
        cue={cue}
        update={vi.fn()}
        commit={vi.fn()}
        resetView={vi.fn()}
      />
    )
    await user.tab()
    await user.tab()
    expect(screen.getByRole('combobox', { name: i18n.t('common:studio.direction') })).toHaveFocus()
    expectNamedControls()
  })
})
