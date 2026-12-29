import { useTranslation } from 'react-i18next'
import { Workflow } from 'lucide-react'
import { SettingsDetailLayout } from '@/components/settings/SettingsDetailLayout'
import { SettingsSection } from '@/components/settings/SettingsSection'
import { FormGroup } from '@/components/settings/FormGroup'
import { DangerToggle } from '@/components/common/DangerToggle'
import { Toggle } from '@/components/shared/Toggle'
import { LanguageChipInput } from '@/components/settings/LanguageChipInput'
import { useConfig, useUpdateConfig } from '@/hooks/useApi'
import { strVal, boolVal, listVal } from '@/lib/configUtils'
import { settingsInputStyle } from '@/styles/settingsShared'

function SectionSkeleton() {
  return (
    <div data-testid="section-skeleton" className="animate-pulse space-y-3 py-2">
      {[...Array(3)].map((_, i) => (
        <div
          key={i}
          className="h-8 rounded"
          style={{ backgroundColor: 'var(--bg-surface-hover)', width: i === 0 ? '70%' : '100%' }}
        />
      ))}
    </div>
  )
}

function ProcessingPipelineContent() {
  const { t } = useTranslation('settings')
  const { t: tS } = useTranslation('settings')
  const { data: config, isLoading } = useConfig()
  const updateConfig = useUpdateConfig()

  const save = (patch: Record<string, unknown>) => updateConfig.mutate(patch)

  if (isLoading) return <SectionSkeleton />

  return (
    <div data-testid="processing-pipeline-content">
      <FormGroup
        explainer="auto_translate"
        label={t('settings.automation.pipeline.autoTranslate', 'Auto-Translate')}
        hint={t(
          'settings.automation.pipeline.autoTranslateHint',
          'Automatically translate downloaded subtitles to the target language.',
        )}
        htmlFor="wanted-auto-translate"
        data-testid="form-group-wanted-auto-translate"
      >
        <Toggle
          checked={boolVal(config, 'wanted_auto_translate', false)}
          onChange={(v) => save({ wanted_auto_translate: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        explainer="any_source"
        label={t(
          'settings.automation.pipeline.anySource',
          'Translate From Any Source Language',
        )}
        hint={t(
          'settings.automation.pipeline.anySourceHint',
          'Translate the missing target from whatever source subtitle exists (any language), preferring the profile/default source. Off: only the preferred source language is used.',
        )}
        htmlFor="auto-translate-any-source"
        data-testid="form-group-auto-translate-any-source"
      >
        <Toggle
          checked={boolVal(config, 'auto_translate_any_source', true)}
          onChange={(v) => save({ auto_translate_any_source: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        label={t(
          'settings.automation.pipeline.sourceLanguages',
          'Source languages (in order of preference)',
        )}
        hint={t(
          'settings.automation.pipeline.sourceLanguagesHint',
          'Languages Sublarr translates from and searches providers for, first one preferred (ISO codes such as en, ja, ar). A language that is not listed is never used as a source.',
        )}
        data-testid="form-group-auto-translate-source-languages"
      >
        <LanguageChipInput
          value={listVal(config, 'auto_translate_source_languages')}
          onChange={(codes) => save({ auto_translate_source_languages: codes })}
        />
      </FormGroup>

      <FormGroup
        label={t(
          'settings.automation.pipeline.providerMultilang',
          'Provider Multi-Language Source Search',
        )}
        hint={t(
          'settings.automation.pipeline.providerMultilangHint',
          'Search providers for source subtitles in multiple languages (more matches, more API usage). Only applies when "any source" is on.',
        )}
        htmlFor="auto-translate-provider-multilang"
        data-testid="form-group-auto-translate-provider-multilang"
      >
        <Toggle
          checked={boolVal(config, 'auto_translate_provider_multilang', true)}
          onChange={(v) => save({ auto_translate_provider_multilang: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        explainer="auto_sync"
        label={t('settings.automation.pipeline.autoSync', 'Auto-Sync')}
        hint={t(
          'settings.automation.pipeline.autoSyncHint',
          'Automatically synchronise subtitles to video timing after download. If a sync result is rejected, auto-sync can instead correct the timing using the embedded dialogue tracks.',
        )}
        htmlFor="auto-sync-after-download"
        data-testid="form-group-auto-sync-after-download"
      >
        <DangerToggle
          settingKey="auto_sync_after_download"
          checked={boolVal(config, 'auto_sync_after_download', false)}
          onChange={(v) => save({ auto_sync_after_download: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      {boolVal(config, 'auto_sync_after_download', false) && (
        <FormGroup
          label={t('translation_backends.reference_repair')}
          hint={t('translation_backends.reference_repair_help')}
          htmlFor="auto-sync-reference-repair"
        >
          <DangerToggle
            settingKey="auto_sync_reference_repair"
            label={t('settings:translation_backends.reference_repair')}
            checked={boolVal(config, 'auto_sync_reference_repair', false)}
            onChange={(v) => save({ auto_sync_reference_repair: v })}
            disabled={updateConfig.isPending}
          />
        </FormGroup>
      )}

      <FormGroup
        explainer="auto_cleanup"
        label={t('settings.automation.pipeline.autoCleanup', 'Auto-Cleanup')}
        hint={t(
          'settings.automation.pipeline.autoCleanupHint',
          'Remove duplicate and redundant subtitle files automatically after extract.',
        )}
        htmlFor="auto-cleanup-after-extract"
        data-testid="form-group-auto-cleanup-after-extract"
      >
        <DangerToggle
          settingKey="auto_cleanup_after_extract"
          checked={boolVal(config, 'auto_cleanup_after_extract', false)}
          onChange={(v) => save({ auto_cleanup_after_extract: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        explainer="common_fixes"
        label={tS('automation_page.auto_common_fixes')}
        hint={tS('automation_page.auto_common_fixes_hint')}
        data-testid="form-group-auto-process-common-fixes"
      >
        <DangerToggle
          settingKey="auto_process_common_fixes"
          checked={boolVal(config, 'auto_process_common_fixes', false)}
          onChange={(v) => save({ auto_process_common_fixes: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        explainer="hi_removal"
        label={tS('automation_page.auto_hi_removal')}
        hint={tS('automation_page.auto_hi_removal_hint')}
        data-testid="form-group-auto-process-hi-removal"
      >
        <DangerToggle
          settingKey="auto_process_hi_removal"
          checked={boolVal(config, 'auto_process_hi_removal', false)}
          onChange={(v) => save({ auto_process_hi_removal: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        explainer="credit_removal"
        label={tS('automation_page.auto_credit_removal')}
        hint={tS('automation_page.auto_credit_removal_hint')}
        data-testid="form-group-auto-process-credit-removal"
      >
        <DangerToggle
          settingKey="auto_process_credit_removal"
          checked={boolVal(config, 'auto_process_credit_removal', false)}
          onChange={(v) => save({ auto_process_credit_removal: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        label={tS('automation_page.nfo_export')}
        hint={tS('automation_page.nfo_export_hint')}
        htmlFor="auto-nfo-export"
        data-testid="form-group-auto-nfo-export"
      >
        <Toggle
          checked={boolVal(config, 'auto_nfo_export', false)}
          onChange={(v) => save({ auto_nfo_export: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        label={tS('automation_page.jellyfin_translate')}
        hint={tS('automation_page.jellyfin_translate_hint')}
        data-testid="form-group-jellyfin-play-translate-enabled"
      >
        <Toggle
          checked={boolVal(config, 'jellyfin_play_translate_enabled', false)}
          onChange={(v) => save({ jellyfin_play_translate_enabled: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        label={tS('automation_page.streaming_enabled')}
        hint={tS('automation_page.streaming_enabled_hint')}
        htmlFor="streaming-enabled"
        data-testid="form-group-streaming-enabled"
      >
        <Toggle
          checked={boolVal(config, 'streaming_enabled', false)}
          onChange={(v) => save({ streaming_enabled: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        label={tS('automation_page.post_processing_enabled')}
        hint={tS('automation_page.post_processing_enabled_hint')}
        data-testid="form-group-post-processing-enabled"
      >
        <Toggle
          checked={boolVal(config, 'post_processing_enabled', false)}
          onChange={(v) => save({ post_processing_enabled: v })}
          disabled={updateConfig.isPending}
        />
      </FormGroup>

      <FormGroup
        label={tS('automation_page.post_download_command')}
        hint={tS('automation_page.post_download_command_hint')}
        htmlFor="post-download-command"
        data-testid="form-group-post-download-command"
      >
        <textarea
          id="post-download-command"
          data-testid="input-post-download-command"
          style={{
            ...settingsInputStyle,
            width: '100%',
            minHeight: '60px',
            resize: 'vertical',
            fontFamily: 'monospace',
            fontSize: '12px',
          }}
          value={strVal(config, 'post_download_command', '')}
          onChange={(e) => save({ post_download_command: e.target.value })}
          disabled={updateConfig.isPending}
          placeholder="z.B. curl -s http://localhost:7878/api/refreshMonitor"
          spellCheck={false}
        />
      </FormGroup>
    </div>
  )
}

export function AutomationPostProcessingPage() {
  const { t } = useTranslation('settings')
  const { t: tS } = useTranslation('settings')

  return (
    <SettingsDetailLayout
      title={tS('post_processing_page.title')}
      subtitle={tS('post_processing_page.subtitle')}
    >
      <div data-testid="section-processing-pipeline">
        <SettingsSection
          title={t('settings.automation.pipeline.title', 'Processing Pipeline')}
          description={t(
            'settings.automation.pipeline.description',
            'Control post-download processing: translation, synchronisation, and cleanup.',
          )}
          icon={<Workflow size={16} style={{ color: 'var(--accent)' }} />}
        >
          <ProcessingPipelineContent />
        </SettingsSection>
      </div>
    </SettingsDetailLayout>
  )
}
