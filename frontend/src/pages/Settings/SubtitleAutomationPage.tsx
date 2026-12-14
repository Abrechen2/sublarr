import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'

import { SettingsDetailLayout } from '@/components/settings/SettingsDetailLayout'
import { SettingsSection } from '@/components/settings/SettingsSection'
import { FormGroup } from '@/components/settings/FormGroup'
import { DuplicateDialogueSettings, type DuplicateMode } from './DuplicateDialogueSettings'
import { Download, ListChecks, Ear, Eraser, Layers, Wrench } from 'lucide-react'
import { DangerToggle } from '@/components/common/DangerToggle'
import { Toggle } from '@/components/shared/Toggle'
import { SignCueKeepTexts } from '@/components/repair/SignCueKeepTexts'
import { LanguageChipInput } from '@/components/settings/LanguageChipInput'
import { toast } from '@/components/shared/Toast'
import { apiErrorMessage } from '@/lib/apiError'
import { useConfig, useUpdateConfig } from '@/hooks/useSystemApi'
import { useAutomationStatus, useRunAutomationNow } from '@/hooks/useWantedApi'

// One settings page for the embedded-subtitle pipeline: extract, pick the
// source (SDH / variants), clean up the container. Stacked cards at the same
// width as the other automation pages; reads/writes go through /api/v1/config.

type AutomationKeys =
  | 'subtitle_automation_enabled'
  | 'subtitle_automation_queue_enabled'
  | 'subtitle_automation_drain_interval_minutes'
  | 'embedded_allow_sdh'
  | 'embedded_sdh_penalty'
  | 'embedded_extract_remove_from_container'
  | 'embedded_sweep_allow_extract'
  | 'embedded_sweep_allow_remove'
  | 'audio_cleanup_allow_remove'
  | 'audio_cleanup_keep_languages'
  | 'embedded_extract_ass_stream_copy'
  | 'cleanup_foreign_tracks_default'
  | 'cleanup_foreign_tracks_keep_und'
  | 'cleanup_track_variant_mode'
  | 'cleanup_keep_forced'
  | 'cleanup_keep_sdh'
  | 'cleanup_sidecar_policy'
  | 'sign_cue_auto_clean'
  | 'duplicate_dialogue_mode'
  | 'duplicate_dialogue_min_witnesses'

function formatDate(iso: string | null): string {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

interface PipelineStep {
  readonly id: string
  readonly title: string
  readonly text: string
  /** undefined = purely informational step, no on/off badge. */
  readonly on?: boolean
}

function PipelineOverview({ cfg }: { readonly cfg: Partial<Record<AutomationKeys, unknown>> }) {
  const { t } = useTranslation('settings')
  const steps: readonly PipelineStep[] = [
    {
      id: 'detect',
      title: t('subtitle_automation_page.pipeline.detect', 'Detect'),
      text: t(
        'subtitle_automation_page.pipeline.detect_text',
        'The scan finds videos that carry subtitle tracks inside the file.'
      ),
    },
    {
      id: 'extract',
      title: t('subtitle_automation_page.pipeline.extract', 'Extract'),
      text: t(
        'subtitle_automation_page.pipeline.extract_text',
        'Matching tracks are saved as subtitle files next to the video.'
      ),
      on: Boolean(cfg.subtitle_automation_enabled),
    },
    {
      id: 'choose',
      title: t('subtitle_automation_page.pipeline.choose', 'Choose'),
      text: t(
        'subtitle_automation_page.pipeline.choose_text',
        'SDH handling and track variants decide which track counts as the source.'
      ),
    },
    {
      id: 'cleanup',
      title: t('subtitle_automation_page.pipeline.cleanup', 'Clean up'),
      text: t(
        'subtitle_automation_page.pipeline.cleanup_text',
        'Optional: tracks nobody needs are removed from the video container.'
      ),
      on: Boolean(
        cfg.cleanup_foreign_tracks_default || cfg.embedded_extract_remove_from_container
      ),
    },
  ]
  return (
    <ol
      data-testid="settings.subtitle-automation.pipeline"
      className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 m-0 p-0 list-none"
    >
      {steps.map((step, i) => (
        <li
          key={step.id}
          className="flex flex-col gap-1.5 p-3.5 border border-[var(--border)] bg-[var(--bg-surface)]"
          style={{ borderRadius: 'var(--radius-lg)' }}
        >
          <div className="flex items-center gap-2">
            <span
              className="flex items-center justify-center w-5 h-5 rounded-full text-[11px] font-bold"
              style={{ backgroundColor: 'var(--accent-bg)', color: 'var(--accent)' }}
            >
              {i + 1}
            </span>
            <span className="text-[13px] font-semibold text-[var(--text-primary)]">{step.title}</span>
            {step.on !== undefined && (
              <span
                className="ml-auto text-[10px] font-semibold px-1.5 py-0.5 rounded"
                style={{
                  color: step.on ? 'var(--success)' : 'var(--text-muted)',
                  backgroundColor: step.on
                    ? 'color-mix(in srgb, var(--success) 14%, transparent)'
                    : 'var(--bg-elevated)',
                }}
              >
                {step.on
                  ? t('subtitle_automation_page.pipeline.on', 'on')
                  : t('subtitle_automation_page.pipeline.off', 'off')}
              </span>
            )}
          </div>
          <p className="text-[12px] leading-relaxed text-[var(--text-muted)] m-0">{step.text}</p>
        </li>
      ))}
    </ol>
  )
}

export function SubtitleAutomationPage() {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { data: config } = useConfig()
  const update = useUpdateConfig()
  const status = useAutomationStatus()
  const runNow = useRunAutomationNow()

  const cfg = (config ?? {}) as Partial<Record<AutomationKeys, unknown>>
  // Policy B (keep_forced / keep_sdh / sidecar_policy) only takes effect in
  // "one_per_language" mode — in "all" mode every variant survives anyway,
  // so those three controls are disabled with a short hint.
  const oneTrackPerLanguage = cfg.cleanup_track_variant_mode === 'one_per_language'

  const set = (key: AutomationKeys, value: unknown) => {
    update.mutate(
      { [key]: value },
      {
        onError: () => toast(tc('errors.save_failed', 'Failed to save'), 'error'),
      }
    )
  }

  return (
    <SettingsDetailLayout
      title={t('subtitle_automation_page.title', 'Subtitle Automation')}
      subtitle={t(
        'subtitle_automation_page.subtitle',
        'Pulls subtitle tracks out of your videos and tidies the containers. Searching, translating and post-processing have their own pages.'
      )}
    >
      <div className="flex flex-col gap-4">
      <PipelineOverview cfg={cfg} />

      {/* Master toggle */}
      <section id="master" data-testid="settings.subtitle-automation.section-master">
      <SettingsSection
        title={t('subtitle_automation_page.master.title', 'Extraction')}
        description={t(
          'subtitle_automation_page.master.description',
          'Pulls embedded subtitle tracks out of your videos and saves them as files next to the video.'
        )}
        icon={<Download size={16} style={{ color: 'var(--accent)' }} />}
      >
        <FormGroup
          explainer="extract"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.master.label', 'Extract embedded subtitles automatically')}
          hint={t(
            'subtitle_automation_page.master.help',
            'The scan and the search pull matching embedded tracks out of the video on their own. Searching providers, translating and post-processing have their own pages and run independently of this switch.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.subtitle_automation_enabled)}
            onChange={(v) => set('subtitle_automation_enabled', v)}
          />
        </FormGroup>
        <FormGroup
          explainer="ass_copy"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.queue.ass_stream_copy', 'Copy ASS tracks unchanged')}
          hint={t(
            'subtitle_automation_page.queue.ass_stream_copy_help',
            'Extracts embedded ASS/SSA tracks by stream copy instead of re-encoding them; re-encodes only when the copy fails. Faster, and avoids stalls on complex tracks.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.embedded_extract_ass_stream_copy)}
            onChange={(v) => set('embedded_extract_ass_stream_copy', v)}
          />
        </FormGroup>
      </SettingsSection>
      </section>

      {/* Queue drain */}
      <section id="queue" data-testid="settings.subtitle-automation.section-queue">
      <SettingsSection
        title={t('subtitle_automation_page.queue.title', 'Background processing')}
        description={t(
          'subtitle_automation_page.queue.description',
          'A worker steps through the list of waiting extractions. Its progress shows here.'
        )}
        icon={<ListChecks size={16} style={{ color: 'var(--accent)' }} />}
      >
        <FormGroup
          labelMaxWidth={620}
          label={t('subtitle_automation_page.queue.enabled', 'Background worker')}
          hint={t(
            'subtitle_automation_page.queue.enabled_help',
            'Works through newly found videos on its own. Off: extraction happens only directly during the scan.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.subtitle_automation_queue_enabled ?? true)}
            onChange={(v) => set('subtitle_automation_queue_enabled', v)}
          />
        </FormGroup>
        <FormGroup
          labelMaxWidth={620}
          label={t('subtitle_automation_page.queue.interval', 'Check every (minutes)')}
          hint={t(
            'subtitle_automation_page.queue.interval_help',
            'Scheduler cadence. Lower = more responsive, higher = lower CPU.'
          )}
        >
          <input
            type="number"
            min={1}
            max={60}
            value={(cfg.subtitle_automation_drain_interval_minutes as number) ?? 2}
            onChange={(e) =>
              set(
                'subtitle_automation_drain_interval_minutes',
                Math.max(1, Math.min(60, Number(e.target.value) || 2))
              )
            }
            className="w-20 px-2 py-1 rounded text-sm bg-page border border-border text-foreground"
          />
        </FormGroup>
        <div className="mt-4 pt-4 border-t border-[var(--border)]">
        {status.isLoading ? (
          <div className="text-sm text-muted">{tc('ui.loading', 'Loading…')}</div>
        ) : status.data ? (
          <div className="space-y-2 text-sm">
            <div className="flex gap-4 flex-wrap">
              <div>
                <span className="text-muted mr-1">
                  {t('subtitle_automation_page.status.pending', 'Pending')}:
                </span>
                <strong>{status.data.queue.pending}</strong>
              </div>
              <div>
                <span className="text-muted mr-1">
                  {t('subtitle_automation_page.status.running', 'Running')}:
                </span>
                <strong>{status.data.queue.running}</strong>
              </div>
              <div>
                <span className="text-muted mr-1">
                  {t('subtitle_automation_page.status.failed', 'Failed')}:
                </span>
                <strong className="text-error">{status.data.queue.failed}</strong>
              </div>
              <div>
                <span className="text-muted mr-1">
                  {t('subtitle_automation_page.status.done', 'Done')}:
                </span>
                <strong>{status.data.queue.done}</strong>
              </div>
            </div>
            <div>
              <span className="text-muted mr-1">
                {t('subtitle_automation_page.status.last_run', 'Last run')}:
              </span>
              {formatDate(status.data.last_run_at)}
            </div>
            {status.data.last_error && (
              <div className="text-error">
                {t('subtitle_automation_page.status.last_error', 'Last error')}:{' '}
                {status.data.last_error}
              </div>
            )}
            <div className="pt-2">
              <button
                className="px-3 py-1.5 rounded text-sm font-medium"
                style={{
                  backgroundColor: 'var(--accent)',
                  color: 'white',
                  border: 'none',
                  cursor: 'pointer',
                }}
                disabled={runNow.isPending || !status.data.enabled}
                onClick={() => {
                  runNow.mutate(undefined, {
                    onSuccess: (r) => {
                      toast(
                        t(
                          'subtitle_automation_page.status.run_started',
                          'Drain triggered ({{n}} processed).',
                          { n: r.processed ?? 0 }
                        ),
                        r.status === 'disabled' ? 'error' : 'success'
                      )
                    },
                    // A failed drain was reported as "queued" (#61 A28).
                    onError: (err) => {
                      toast(
                        apiErrorMessage(
                          err,
                          t('subtitle_automation_page.status.run_failed', 'The drain failed.')
                        ),
                        'error'
                      )
                    },
                  })
                }}
              >
                {t('subtitle_automation_page.status.run_now', 'Run now')}
              </button>
            </div>
          </div>
        ) : null}
        </div>
      </SettingsSection>
      </section>

      {/* SDH */}
      <section id="sdh" data-testid="settings.subtitle-automation.section-sdh">
      <SettingsSection
        title={t('subtitle_automation_page.sdh.title', 'SDH Tolerance')}
        description={t(
          'subtitle_automation_page.sdh.description',
          'Whether SDH/CC tracks (Subtitles for Deaf / Hard-of-Hearing) are acceptable sources.'
        )}
        icon={<Ear size={16} style={{ color: 'var(--accent)' }} />}
      >
        <FormGroup
          explainer="sdh"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.sdh.allow', 'Allow SDH as source')}
          hint={t(
            'subtitle_automation_page.sdh.allow_help',
            'Many Disney/Marvel rips only ship English as SDH. Keep this on unless you truly never want SDH extracted.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.embedded_allow_sdh ?? true)}
            onChange={(v) => set('embedded_allow_sdh', v)}
          />
        </FormGroup>
        <FormGroup
          labelMaxWidth={620}
          label={t('subtitle_automation_page.sdh.penalty', 'SDH score penalty')}
          hint={t(
            'subtitle_automation_page.sdh.penalty_help',
            'Points subtracted from SDH tracks so a non-SDH track wins a tie.'
          )}
        >
          <input
            type="number"
            min={0}
            max={50}
            value={(cfg.embedded_sdh_penalty as number) ?? 5}
            onChange={(e) =>
              set(
                'embedded_sdh_penalty',
                Math.max(0, Math.min(50, Number(e.target.value) || 0))
              )
            }
            className="w-20 px-2 py-1 rounded text-sm bg-page border border-border text-foreground"
          />
        </FormGroup>
      </SettingsSection>
      </section>

      {/* Foreign track cleanup */}
      <section id="cleanup" data-testid="settings.subtitle-automation.section-cleanup">
      <SettingsSection
        title={t('subtitle_automation_page.cleanup.title', 'Foreign-Track Cleanup')}
        icon={<Eraser size={16} style={{ color: 'var(--accent)' }} />}
        description={t(
          'subtitle_automation_page.cleanup.description',
          'After extraction succeeds, remove non-target-language subtitle tracks from the container. Backups go to the trash folder — nothing is permanently deleted.'
        )}
      >
        <p className="m-0 mb-2 text-[12px] leading-relaxed text-[var(--text-muted)]" data-testid="cleanup-existing-hint">
          {t('subtitle_automation_page.cleanup.existing_hint', 'These switches apply to new videos. For videos already in your library see')}{' '}
          <a href="#sweeps" className="text-[var(--accent)] underline">
            {t('subtitle_automation_page.cleanup.existing_link', 'Clean up existing library')}
          </a>
          .
        </p>
        <FormGroup
          explainer="remove_extracted"
          labelMaxWidth={620}
          label={t(
            'subtitle_automation_page.cleanup.remove_extracted',
            'Remove extracted streams from container'
          )}
          hint={t(
            'subtitle_automation_page.cleanup.remove_extracted_help',
            'After extracting a stream to a sidecar, remux it out of the video file (backup goes to the trash folder). Off by default — keep-language streams are never removed, and hardlinked files follow the remux hardlink policy.'
          )}
        >
          <DangerToggle
            settingKey="embedded_extract_remove_from_container"
            checked={Boolean(cfg.embedded_extract_remove_from_container)}
            onChange={(v) => set('embedded_extract_remove_from_container', v)}
          />
        </FormGroup>
        <FormGroup
          explainer="foreign_cleanup"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.default', 'Strip by default')}
          hint={t(
            'subtitle_automation_page.cleanup.default_help',
            'Global default; per-series overrides live on the series settings panel.'
          )}
        >
          <DangerToggle
            settingKey="cleanup_foreign_tracks_default"
            checked={Boolean(cfg.cleanup_foreign_tracks_default)}
            onChange={(v) => set('cleanup_foreign_tracks_default', v)}
          />
        </FormGroup>
        <FormGroup
          explainer="keep_und"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.keep_und', 'Keep undetermined (und)')}
          hint={t(
            'subtitle_automation_page.cleanup.keep_und_help',
            'Preserve tracks where the language tag is "und". Leave off unless your library has unlabelled subs you want to keep.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.cleanup_foreign_tracks_keep_und)}
            onChange={(v) => set('cleanup_foreign_tracks_keep_und', v)}
          />
        </FormGroup>

      </SettingsSection>
      </section>

      <section id="variants" data-testid="settings.subtitle-automation.section-variants">
      <SettingsSection
        title={t('subtitle_automation_page.variants.title', 'Track variants')}
        description={t('subtitle_automation_page.variants.description', 'Which of several tracks of one language stays when tracks are removed.')}
        icon={<Layers size={16} style={{ color: 'var(--accent)' }} />}
      >
        {/* 1.15.0 — track variant policy: one main track per language,
            forced/SDH keep, and what to do when a real sidecar already
            covers a language. */}
        <FormGroup
          explainer="variants"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.variant_mode', 'Varianten je Sprache')}
          hint={t(
            'subtitle_automation_page.cleanup.variant_mode_help',
            'Eine Hauptspur behält pro Sprache die beste volle Spur (ASS vor SRT vor Bild).'
          )}
        >
          <select
            className="bg-surface text-foreground border border-border rounded-md px-2 py-1 text-sm"
            value={String(cfg.cleanup_track_variant_mode ?? 'all')}
            onChange={(e) => set('cleanup_track_variant_mode', e.target.value)}
          >
            <option value="all">
              {t('subtitle_automation_page.cleanup.variant_all', 'Alle Varianten behalten')}
            </option>
            <option value="one_per_language">
              {t('subtitle_automation_page.cleanup.variant_one', 'Eine Hauptspur pro Sprache')}
            </option>
          </select>
        </FormGroup>
        <FormGroup
          explainer="variants"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.keep_forced', 'Forced behalten')}
          hint={
            oneTrackPerLanguage
              ? undefined
              : t(
                  'subtitle_automation_page.cleanup.variant_only_hint',
                  'Wirkt nur bei "Eine Hauptspur pro Sprache".'
                )
          }
        >
          <Toggle
            checked={cfg.cleanup_keep_forced !== false}
            disabled={!oneTrackPerLanguage}
            onChange={(v) => set('cleanup_keep_forced', v)}
          />
        </FormGroup>
        <FormGroup
          explainer="variants"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.keep_sdh', 'SDH behalten')}
          hint={
            oneTrackPerLanguage
              ? undefined
              : t(
                  'subtitle_automation_page.cleanup.variant_only_hint',
                  'Wirkt nur bei "Eine Hauptspur pro Sprache".'
                )
          }
        >
          <Toggle
            checked={Boolean(cfg.cleanup_keep_sdh)}
            disabled={!oneTrackPerLanguage}
            onChange={(v) => set('cleanup_keep_sdh', v)}
          />
        </FormGroup>
        <FormGroup
          explainer="sidecar_policy"
          labelMaxWidth={620}
          label={t(
            'subtitle_automation_page.cleanup.sidecar_policy',
            'Wenn ein echter Untertitel daneben liegt'
          )}
          hint={
            oneTrackPerLanguage
              ? t(
                  'subtitle_automation_page.cleanup.sidecar_policy_help',
                  'Maschinelle Übersetzungen zählen nie. Der Remux lässt sich nicht rückgängig machen.'
                )
              : t(
                  'subtitle_automation_page.cleanup.variant_only_hint',
                  'Wirkt nur bei "Eine Hauptspur pro Sprache".'
                )
          }
        >
          <select
            className="bg-surface text-foreground border border-border rounded-md px-2 py-1 text-sm disabled:opacity-50 disabled:cursor-not-allowed"
            value={String(cfg.cleanup_sidecar_policy ?? 'keep_embedded')}
            disabled={!oneTrackPerLanguage}
            onChange={(e) => set('cleanup_sidecar_policy', e.target.value)}
          >
            <option value="keep_embedded">
              {t('subtitle_automation_page.cleanup.sidecar_keep', 'Eingebettete Spur behalten')}
            </option>
            <option value="drop_if_real_sidecar">
              {t('subtitle_automation_page.cleanup.sidecar_drop', 'Eingebettete Hauptspur entfernen')}
            </option>
          </select>
        </FormGroup>
      </SettingsSection>
      </section>

      <section id="sign-cues" data-testid="settings.subtitle-automation.section-sign-cues">
      <SettingsSection
        title={t('subtitle_automation_page.sign_cues.title', 'Sign cues in SRT files')}
        icon={<Eraser size={16} style={{ color: 'var(--accent)' }} />}
        description={t(
          'subtitle_automation_page.sign_cues.description',
          'Some SRT files hold translated signs as lines that sit over the dialogue. Existing files are checked by hand under Repair; this switch handles the files that appear later.'
        )}
      >
        <FormGroup
          explainer="sign_cues"
          labelMaxWidth={620}
          label={tc('repair.sign_cues.auto_label')}
          hint={tc('repair.sign_cues.auto_desc')}
        >
          <DangerToggle
            settingKey="sign_cue_auto_clean"
            checked={Boolean(cfg.sign_cue_auto_clean)}
            onChange={(v) => set('sign_cue_auto_clean', v)}
          />
        </FormGroup>
        <FormGroup
          labelMaxWidth={620}
          label={tc('repair.sign_cues.keep_label')}
          hint={tc('repair.sign_cues.keep_desc')}
        >
          <SignCueKeepTexts />
        </FormGroup>
        <p className="m-0 mt-2 text-[12px] leading-relaxed text-[var(--text-muted)]">
          {t('subtitle_automation_page.sign_cues.existing_hint', 'For files already in your library see')}{' '}
          <Link to="/repair" className="text-[var(--accent)] underline">
            {t('subtitle_automation_page.sign_cues.existing_link', 'Repair')}
          </Link>
          .
        </p>
      </SettingsSection>
      </section>

      <section id="duplicates" data-testid="settings.subtitle-automation.section-duplicates">
      <SettingsSection
        title={t('subtitle_automation_page.duplicates.title')}
        icon={<Eraser size={16} style={{ color: 'var(--accent)' }} />}
        description={t('subtitle_automation_page.duplicates.description')}
      >
        <DuplicateDialogueSettings
          mode={(cfg.duplicate_dialogue_mode as DuplicateMode | undefined) ?? 'off'}
          witnesses={Number(cfg.duplicate_dialogue_min_witnesses ?? 3)}
          onChange={set}
        />
      </SettingsSection>
      </section>

      <section id="sweeps" data-testid="settings.subtitle-automation.section-sweeps">
      <SettingsSection
        title={t('subtitle_automation_page.sweeps.title', 'Repair sweeps and audio')}
        description={t('subtitle_automation_page.sweeps.description', 'What the repair sweeps and the audio cleanup may do. Everything here is off until you switch it on; the preview always works.')}
        icon={<Wrench size={16} style={{ color: 'var(--accent)' }} />}
      >
        <p className="m-0 mb-2 text-[12px] leading-relaxed text-[var(--text-muted)]" data-testid="sweeps-start-hint">
          {t('subtitle_automation_page.sweeps.start_hint', 'You start these runs yourself under')}{' '}
          <Link to="/repair" className="text-[var(--accent)] underline">
            {t('subtitle_automation_page.sweeps.start_link', 'Repair')}
          </Link>
          .
        </p>
        <FormGroup
          explainer="sweep_extract"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.sweep_extract', 'Sweep: allow extraction')}
          hint={t(
            'subtitle_automation_page.cleanup.sweep_extract_help',
            'Lets the cleanup sweep (Repair) write every embedded text track of a video as a sidecar. Off by default; the preview always works.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.embedded_sweep_allow_extract)}
            onChange={(v) => set('embedded_sweep_allow_extract', v)}
          />
        </FormGroup>
        <FormGroup
          explainer="sweep_remove"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.sweep_remove', 'Sweep: allow removal')}
          hint={t(
            'subtitle_automation_page.cleanup.sweep_remove_help',
            'Lets the cleanup sweep remux tracks of unwanted languages out of the container (backup goes to the trash). Off by default.'
          )}
        >
          <DangerToggle
            settingKey="embedded_sweep_allow_remove"
            checked={Boolean(cfg.embedded_sweep_allow_remove)}
            onChange={(v) => set('embedded_sweep_allow_remove', v)}
          />
        </FormGroup>
        <FormGroup
          explainer="audio_cleanup"
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.audio_remove', 'Audio cleanup: allow removal')}
          hint={t(
            'subtitle_automation_page.cleanup.audio_remove_help',
            'Lets the audio cleanup (Repair) remux audio tracks of languages that are not on the keep list out of the container (backup goes to the trash). Off by default; the preview and the dry run always work.'
          )}
        >
          <DangerToggle
            settingKey="audio_cleanup_allow_remove"
            checked={Boolean(cfg.audio_cleanup_allow_remove)}
            onChange={(v) => set('audio_cleanup_allow_remove', v)}
          />
        </FormGroup>
        <FormGroup
          labelMaxWidth={620}
          label={t('subtitle_automation_page.cleanup.audio_keep', 'Audio cleanup: keep languages')}
          hint={t(
            'subtitle_automation_page.cleanup.audio_keep_help',
            'Audio tracks in these languages stay (ISO codes such as de, en, ja). Tracks without a language, tracks marked original and the last track always stay.'
          )}
        >
          <LanguageChipInput
            value={Array.isArray(cfg.audio_cleanup_keep_languages) ? (cfg.audio_cleanup_keep_languages as string[]) : []}
            onChange={(v) => set('audio_cleanup_keep_languages', v)}
          />
        </FormGroup>
      </SettingsSection>
      </section>


      </div>
    </SettingsDetailLayout>
  )
}
