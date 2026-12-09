import { useTranslation } from 'react-i18next'

import { SettingsDetailLayout } from '@/components/settings/SettingsDetailLayout'
import { SettingsSection } from '@/components/settings/SettingsSection'
import { FormLayout } from '@/components/settings/layouts'
import type { FormSectionDef } from '@/components/settings/layouts'
import { SettingRow } from '@/components/shared/SettingRow'
import { DangerToggle } from '@/components/common/DangerToggle'
import { Toggle } from '@/components/shared/Toggle'
import { LanguageChipInput } from '@/components/settings/LanguageChipInput'
import { toast } from '@/components/shared/Toast'
import { apiErrorMessage } from '@/lib/apiError'
import { useConfig, useUpdateConfig } from '@/hooks/useSystemApi'
import { useAutomationStatus, useRunAutomationNow } from '@/hooks/useWantedApi'

// Settings Template B (FormLayout). Five sections, under the 6-cap.
// titleKeys reuse existing subtitle_automation_page.<group>.title strings
// so TOC + section headings stay in sync (single source of truth).
const SECTIONS: readonly FormSectionDef[] = [
  { id: 'master',  titleKey: 'subtitle_automation_page.master.title' },
  { id: 'queue',   titleKey: 'subtitle_automation_page.queue.title' },
  { id: 'sdh',     titleKey: 'subtitle_automation_page.sdh.title' },
  { id: 'cleanup', titleKey: 'subtitle_automation_page.cleanup.title' },
  { id: 'status',  titleKey: 'subtitle_automation_page.status.title' },
]

// 0.71.0 — one settings page, one master toggle, three granular sub-toggles,
// plus a live status card. Uses the existing grouped ScanningSettings view so
// reads/writes go through /api/v1/config without per-key plumbing.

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

function formatDate(iso: string | null): string {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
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
        'One-click pipeline for embedded extract, SDH handling, and foreign-track cleanup'
      )}
    >
      <FormLayout sections={SECTIONS}>

      {/* Master toggle */}
      <section id="master" data-testid="settings.subtitle-automation.section-master">
      <SettingsSection
        title={t('subtitle_automation_page.master.title', 'Automation')}
        description={t(
          'subtitle_automation_page.master.description',
          'Master switch for the entire pipeline. When off, the sub-toggles below are honored individually.'
        )}
      >
        <SettingRow
          label={t('subtitle_automation_page.master.label', 'Enable full automation')}
          description={t(
            'subtitle_automation_page.master.help',
            'On: embedded subs auto-extract, SDH is a valid fallback, and foreign-language tracks can be cleaned from containers.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.subtitle_automation_enabled)}
            onChange={(v) => set('subtitle_automation_enabled', v)}
          />
        </SettingRow>
      </SettingsSection>
      </section>

      {/* Queue drain */}
      <section id="queue" data-testid="settings.subtitle-automation.section-queue">
      <SettingsSection
        title={t('subtitle_automation_page.queue.title', 'Auto-Extract Queue')}
        description={t(
          'subtitle_automation_page.queue.description',
          'Drain worker that runs until every pending embedded extract has landed on disk.'
        )}
      >
        <SettingRow
          label={t('subtitle_automation_page.queue.enabled', 'Drain worker')}
          description={t(
            'subtitle_automation_page.queue.enabled_help',
            'Processes new library items automatically. Falls back to the legacy "Auto-Extract on scan" behavior when off.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.subtitle_automation_queue_enabled ?? true)}
            onChange={(v) => set('subtitle_automation_queue_enabled', v)}
          />
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.queue.interval', 'Drain interval (minutes)')}
          description={t(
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
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.queue.ass_stream_copy', 'Copy ASS tracks unchanged')}
          description={t(
            'subtitle_automation_page.queue.ass_stream_copy_help',
            'Extracts embedded ASS/SSA tracks by stream copy instead of re-encoding them; re-encodes only when the copy fails. Faster, and avoids stalls on complex tracks.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.embedded_extract_ass_stream_copy)}
            onChange={(v) => set('embedded_extract_ass_stream_copy', v)}
          />
        </SettingRow>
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
      >
        <SettingRow
          label={t('subtitle_automation_page.sdh.allow', 'Allow SDH as source')}
          description={t(
            'subtitle_automation_page.sdh.allow_help',
            'Many Disney/Marvel rips only ship English as SDH. Keep this on unless you truly never want SDH extracted.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.embedded_allow_sdh ?? true)}
            onChange={(v) => set('embedded_allow_sdh', v)}
          />
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.sdh.penalty', 'SDH score penalty')}
          description={t(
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
        </SettingRow>
      </SettingsSection>
      </section>

      {/* Foreign track cleanup */}
      <section id="cleanup" data-testid="settings.subtitle-automation.section-cleanup">
      <SettingsSection
        title={t('subtitle_automation_page.cleanup.title', 'Foreign-Track Cleanup')}
        description={t(
          'subtitle_automation_page.cleanup.description',
          'After extraction succeeds, remove non-target-language subtitle tracks from the container. Backups go to the trash folder — nothing is permanently deleted.'
        )}
      >
        <SettingRow
          label={t(
            'subtitle_automation_page.cleanup.remove_extracted',
            'Remove extracted streams from container'
          )}
          description={t(
            'subtitle_automation_page.cleanup.remove_extracted_help',
            'After extracting a stream to a sidecar, remux it out of the video file (backup goes to the trash folder). Off by default — keep-language streams are never removed, and hardlinked files follow the remux hardlink policy.'
          )}
        >
          <DangerToggle
            settingKey="embedded_extract_remove_from_container"
            checked={Boolean(cfg.embedded_extract_remove_from_container)}
            onChange={(v) => set('embedded_extract_remove_from_container', v)}
          />
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.cleanup.default', 'Strip by default')}
          description={t(
            'subtitle_automation_page.cleanup.default_help',
            'Global default; per-series overrides live on the series settings panel.'
          )}
        >
          <DangerToggle
            settingKey="cleanup_foreign_tracks_default"
            checked={Boolean(cfg.cleanup_foreign_tracks_default)}
            onChange={(v) => set('cleanup_foreign_tracks_default', v)}
          />
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.cleanup.keep_und', 'Keep undetermined (und)')}
          description={t(
            'subtitle_automation_page.cleanup.keep_und_help',
            'Preserve tracks where the language tag is "und". Leave off unless your library has unlabelled subs you want to keep.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.cleanup_foreign_tracks_keep_und)}
            onChange={(v) => set('cleanup_foreign_tracks_keep_und', v)}
          />
        </SettingRow>

        {/* 1.15.0 — track variant policy: one main track per language,
            forced/SDH keep, and what to do when a real sidecar already
            covers a language. */}
        <SettingRow
          label={t('subtitle_automation_page.cleanup.variant_mode', 'Varianten je Sprache')}
          description={t(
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
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.cleanup.keep_forced', 'Forced behalten')}
          description={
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
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.cleanup.keep_sdh', 'SDH behalten')}
          description={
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
        </SettingRow>
        <SettingRow
          label={t(
            'subtitle_automation_page.cleanup.sidecar_policy',
            'Wenn ein echter Untertitel daneben liegt'
          )}
          description={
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
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.cleanup.sweep_extract', 'Sweep: allow extraction')}
          description={t(
            'subtitle_automation_page.cleanup.sweep_extract_help',
            'Lets the cleanup sweep (Repair) write every embedded text track of a video as a sidecar. Off by default; the preview always works.'
          )}
        >
          <Toggle
            checked={Boolean(cfg.embedded_sweep_allow_extract)}
            onChange={(v) => set('embedded_sweep_allow_extract', v)}
          />
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.cleanup.sweep_remove', 'Sweep: allow removal')}
          description={t(
            'subtitle_automation_page.cleanup.sweep_remove_help',
            'Lets the cleanup sweep remux tracks of unwanted languages out of the container (backup goes to the trash). Off by default.'
          )}
        >
          <DangerToggle
            settingKey="embedded_sweep_allow_remove"
            checked={Boolean(cfg.embedded_sweep_allow_remove)}
            onChange={(v) => set('embedded_sweep_allow_remove', v)}
          />
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.cleanup.audio_remove', 'Audio cleanup: allow removal')}
          description={t(
            'subtitle_automation_page.cleanup.audio_remove_help',
            'Lets the audio cleanup (Repair) remux audio tracks of languages that are not on the keep list out of the container (backup goes to the trash). Off by default; the preview and the dry run always work.'
          )}
        >
          <DangerToggle
            settingKey="audio_cleanup_allow_remove"
            checked={Boolean(cfg.audio_cleanup_allow_remove)}
            onChange={(v) => set('audio_cleanup_allow_remove', v)}
          />
        </SettingRow>
        <SettingRow
          label={t('subtitle_automation_page.cleanup.audio_keep', 'Audio cleanup: keep languages')}
          description={t(
            'subtitle_automation_page.cleanup.audio_keep_help',
            'Audio tracks in these languages stay (ISO codes such as de, en, ja). Tracks without a language, tracks marked original and the last track always stay.'
          )}
        >
          <LanguageChipInput
            value={Array.isArray(cfg.audio_cleanup_keep_languages) ? (cfg.audio_cleanup_keep_languages as string[]) : []}
            onChange={(v) => set('audio_cleanup_keep_languages', v)}
          />
        </SettingRow>
      </SettingsSection>
      </section>

      {/* Live status card */}
      <section id="status" data-testid="settings.subtitle-automation.section-status">
      <SettingsSection
        title={t('subtitle_automation_page.status.title', 'Live Status')}
        description={t(
          'subtitle_automation_page.status.description',
          'Queue counts refresh every 5 seconds.'
        )}
      >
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
      </SettingsSection>
      </section>

      </FormLayout>
    </SettingsDetailLayout>
  )
}
