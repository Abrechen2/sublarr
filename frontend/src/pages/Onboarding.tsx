import { serverText } from '@/lib/serverText'
import { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { updateConfig, completeOnboarding, getMediaServerTypes, saveMediaServerInstances, testMediaServer, saveWatchedFolder, triggerStandaloneScan, getScoringPreset, importScoringPreset, getConfig, getMediaServerInstances } from '@/api/client'
import type { SetupProfile } from '@/api/health'
import { testSonarrInstance, testRadarrInstance, testApiKey } from '@/api/settings'
import { toast } from '@/components/shared/Toast'
import { apiErrorMessage } from '@/lib/apiError'
import { Loader2, CheckCircle, ArrowRight, ArrowLeft, Server, Globe, Search, Play, Monitor, Plus, TestTube, Trash2, Eye, EyeOff, FolderOpen, Languages, Zap, AlertCircle, Clapperboard, Sparkles, Library, Gauge } from 'lucide-react'
import type { MediaServerType, MediaServerInstance, MediaServerTestResult } from '@/lib/types'
import { AutomationOverview } from '@/components/onboarding/AutomationOverview'
import { SetupSummary } from '@/components/onboarding/SetupSummary'
import { ProfileBackendNotice } from '@/components/onboarding/ProfileBackendNotice'
import { fromConfig, touchedValues } from '@/components/onboarding/savedValues'
import { nextSteps } from '@/components/onboarding/nextSteps'
import { TranslationStep } from '@/components/onboarding/TranslationStep'
import { useTranslationSetup } from '@/components/onboarding/useTranslationSetup'
import { clearOnboardingPending, isFirstRun } from '@/components/Setup/onboardingRedirect'
import { useCompleteSetup, useOnboardingStatus, useSetupStatus } from '@/hooks/useSystemApi'

export const ALL_STEPS = [
  { id: 'mode', titleKey: 'steps.mode', icon: Server, descKey: 'mode_step.description' },
  { id: 'library', titleKey: 'steps.library', icon: Library, descKey: 'library_step.description' },
  { id: 'arr', titleKey: 'steps.arr', icon: Server, descKey: 'arr_step.description' },
  { id: 'standalone', titleKey: 'steps.standalone', icon: FolderOpen, descKey: 'standalone_step.description' },
  { id: 'pathmapping', titleKey: 'steps.pathmapping', icon: Globe, descKey: 'pathmapping_step.description' },
  { id: 'language', titleKey: 'steps.language', icon: Languages, descKey: 'language_step.description' },
  { id: 'providers', titleKey: 'steps.providers', icon: Search, descKey: 'providers_step.description' },
  { id: 'automation', titleKey: 'steps.automation', icon: Zap, descKey: 'automation_step.description' },
  { id: 'translation', titleKey: 'steps.translation', icon: Languages, descKey: 'translation_step.description' },
  { id: 'mediaservers', titleKey: 'steps.mediaservers', icon: Monitor, descKey: 'mediaservers_step.description' },
  { id: 'performance', titleKey: 'steps.performance', icon: Gauge, descKey: 'performance_step.description' },
  { id: 'scan', titleKey: 'steps.scan', icon: Play, descKey: 'scan_step.description' },
]

export function getVisibleSteps(setupMode: 'arr' | 'standalone' | null) {
  if (!setupMode) return [ALL_STEPS[0]] // only setup mode step
  if (setupMode === 'arr') {
    return ALL_STEPS.filter(s =>
      ['mode', 'library', 'arr', 'pathmapping', 'language', 'providers', 'automation', 'translation', 'mediaservers', 'performance', 'scan'].includes(s.id)
    )
  }
  // standalone: skip arr and pathmapping
  return ALL_STEPS.filter(s =>
    ['mode', 'library', 'standalone', 'language', 'providers', 'automation', 'translation', 'mediaservers', 'performance', 'scan'].includes(s.id)
  )
}

export type LibraryType = 'anime' | 'movies' | 'mixed'

// Which bundled scoring preset each library type applies. `mixed` keeps the
// (already anime-first, balanced) defaults untouched.
export const LIBRARY_TYPE_PRESET: Record<LibraryType, string | null> = {
  anime: 'Anime',
  movies: 'Movies',
  mixed: null,
}

export type OnboardingValues = Record<string, string>

// Keys of `values` that only drive the wizard's own controls. The backend
// knows no such settings and refuses the whole save on an unknown key, which
// left every wizard step at "Failed to save settings" from 1.14.0 to 1.18.3.
const UI_ONLY_KEYS = ['automation_enabled', 'search_interval_hours'] as const
export const ARR_ONLY_KEYS = ['sonarr_url', 'sonarr_api_key', 'radarr_url', 'radarr_api_key', 'path_mapping'] as const
export const STANDALONE_ONLY_KEYS = ['tmdb_api_key', 'tvdb_api_key'] as const
/** The config the wizard saves: non-empty values of the chosen setup mode,
 *  with the automation toggle and interval as the wanted-search interval. */
export function buildOnboardingPayload(
  values: OnboardingValues,
  setupMode: 'arr' | 'standalone' | null,
): Record<string, string> {
  const payload: Record<string, string> = {}
  for (const [k, v] of Object.entries(values)) {
    if (v) payload[k] = v
  }
  const otherMode = setupMode === 'arr' ? STANDALONE_ONLY_KEYS : setupMode === 'standalone' ? ARR_ONLY_KEYS : []
  for (const k of [...otherMode, ...UI_ONLY_KEYS]) delete payload[k]
  if (values.automation_enabled) {
    payload.wanted_search_interval_hours =
      values.automation_enabled === 'true' ? values.search_interval_hours || '24' : '0'
  }
  return payload
}

const inputStyle = {
  backgroundColor: 'var(--bg-primary)',
  border: '1px solid var(--border)',
  color: 'var(--text-primary)',
  fontFamily: 'var(--font-mono)',
  fontSize: '13px',
}

// Single source of truth for the onboarding language dropdowns (N4).
// Order matters — the first entry is the default offered to new users.
const TARGET_LANG_CODES = ['de','en','fr','es','it','pt','nl','pl','zh','ja','ko','hr','sr','cs','hu','ro','tr','ru','ar','he','el'] as const
// Any target works as a source too; the usual ones come first.
const SOURCE_LANG_CODES: readonly string[] = [...new Set(['en','ja','ko','zh','de','fr','es', ...TARGET_LANG_CODES])]

const withSaved = (codes: readonly string[], saved: string) =>
  codes.includes(saved) ? codes : [...codes, saved]

const INTERVAL_HOURS = ['1', '3', '6', '12', '24']

// Module-level Field input (B1). Defining inputs inside the parent component
// remounts the underlying <input> on every render, which drops keyboard focus
// after every keystroke. Caller resolves value + onChange explicitly so this
// component carries no closure over parent state.
type FieldProps = {
  label: string
  type?: string
  placeholder?: string
  value: string
  onChange: (next: string) => void
  autoComplete?: string
}

function Field({ label, type = 'text', placeholder = '', value, onChange, autoComplete }: FieldProps) {
  return (
    <div className="space-y-1.5">
      <label className="block text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
        {label}
      </label>
      <input
        type={type}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        autoComplete={autoComplete ?? (type === 'password' ? 'new-password' : 'off')}
        spellCheck={false}
        className="w-full px-3 py-2 rounded-md text-sm focus:outline-none"
        style={inputStyle}
      />
    </div>
  )
}

let _uid = 0
const nextUid = () => `ms-${++_uid}-${Date.now().toString(36)}`

export default function Onboarding() {
  const { t } = useTranslation('onboarding')
  const { t: tc } = useTranslation('common')
  const navigate = useNavigate()
  const [step, setStep] = useState(0)
  const [saving, setSaving] = useState(false)
  // Tracks which connection test is in-flight ('sonarr' | 'radarr' | 'tmdb' | 'tvdb' | null)
  // so concurrent click on a different button doesn't show the wrong spinner.
  const [testing, setTesting] = useState<string | null>(null)
  const [scanStarted, setScanStarted] = useState(false)
  const [setupMode, setSetupMode] = useState<'arr' | 'standalone' | null>(null)
  const [libraryType, setLibraryType] = useState<LibraryType | null>(null)

  // Performance profile step. Only a card the user picks is written; a re-run
  // shows the saved profile instead of the hardware recommendation.
  const { data: setupStatus, isLoading: setupLoading } = useSetupStatus()
  const { data: onboardingStatus, isLoading: onboardingLoading } = useOnboardingStatus()
  const { mutateAsync: completeSetup } = useCompleteSetup()
  const queryClient = useQueryClient()
  const [pickedProfile, setPickedProfile] = useState<SetupProfile | null>(null)
  const benchmark = setupStatus?.benchmark
  const perfProfile = pickedProfile
    ?? (setupStatus ? setupStatus.scheduler_profile ?? setupStatus.benchmark.recommended_profile : null)
  // A first run has no way out; a re-run from settings can be cancelled.
  const firstRun = isFirstRun(onboardingStatus, setupStatus)
  const statusLoading = setupLoading || onboardingLoading

  const visibleSteps = getVisibleSteps(setupMode)
  const currentStepDef = visibleSteps[step] || visibleSteps[0]
  const translation = useTranslationSetup(currentStepDef.id === 'translation')
  // Folders already stored, so going back to the step does not add them twice.
  const savedFolders = useRef(new Set<string>())

  // Standalone folder state
  const [standaloneFolders, setStandaloneFolders] = useState<{ path: string; label: string }[]>([])
  const [newFolderPath, setNewFolderPath] = useState('')

  const [values, setValues] = useState({
    sonarr_url: '',
    sonarr_api_key: '',
    radarr_url: '',
    radarr_api_key: '',
    path_mapping: '',
    opensubtitles_api_key: '',
    jimaku_api_key: '',
    subdl_api_key: '',
    target_language: 'de',
    target_language_name: 'German',
    source_language: 'en',
    source_language_name: 'English',
    tmdb_api_key: '',
    tvdb_api_key: '',
    automation_enabled: 'true',
    search_interval_hours: '6',
    upgrade_enabled: 'true',
  })

  // Media server state.
  // Stable per-instance ids decouple show-password / test-result state from the
  // array index, so removing instance #1 doesn't shift visibility flags from #2
  // onto the wrong row (N1). Two parallel arrays kept in sync via add/remove.
  const [msTypes, setMsTypes] = useState<MediaServerType[]>([])
  const [msInstances, setMsInstances] = useState<MediaServerInstance[]>([])
  const msInstanceIds = useRef<string[]>([])
  const [msTestResults, setMsTestResults] = useState<Record<string, MediaServerTestResult | 'testing'>>({})
  const [msShowPasswords, setMsShowPasswords] = useState<Record<string, boolean>>({})
  const [msTypesError, setMsTypesError] = useState(false)
  // Saving replaces the whole list, so it must hold the saved servers first.
  const msDirty = useRef(false)


  // Load media server types when reaching that step. On failure we surface a
  // retry button (N3); the previous catch block ignored the error so users sat
  // in front of an indefinite loading spinner.
  const loadMsTypes = () => {
    setMsTypesError(false)
    Promise.all([getMediaServerTypes(), getMediaServerInstances()])
      .then(([ts, saved]) => {
        msInstanceIds.current = saved.map(() => nextUid())
        setMsInstances(saved)
        setMsTypes(ts)
      })
      .catch(() => setMsTypesError(true))
  }

  useEffect(() => {
    if (currentStepDef.id === 'mediaservers' && msTypes.length === 0 && !msTypesError) {
      loadMsTypes()
    }
  }, [currentStepDef.id, msTypes.length, msTypesError])

  // Show what is configured; only what the user changes is written back.
  const touched = useRef(new Set<string>())
  const [stored, setStored] = useState<string[]>([])
  const [configLoading, setConfigLoading] = useState(true)

  useEffect(() => {
    getConfig()
      .then((config) => {
        const saved = fromConfig(config)
        setStored(saved.stored)
        setValues((v) => {
          const next: Record<string, string> = { ...v }
          for (const [k, val] of Object.entries(saved.values)) {
            if (!touched.current.has(k)) next[k] = val
          }
          return next as typeof v
        })
      })
      // Unreadable: the form keeps its defaults, none of which gets written.
      .catch(() => toast(t('errors.config_load'), 'error'))
      .finally(() => setConfigLoading(false))
  }, [])

  const change = (changes: Record<string, string>) => {
    for (const key of Object.keys(changes)) touched.current.add(key)
    setValues((v) => ({ ...v, ...changes }))
  }
  const set = (key: string, val: string) => change({ [key]: val })

  // A re-run keeps the scoring as it is unless another library type is picked.
  useEffect(() => {
    if (!statusLoading && !firstRun) setLibraryType((prev) => prev ?? 'mixed')
  }, [statusLoading, firstRun])

  // Keys that only apply to one setup mode (ARR_ONLY_KEYS /
  // STANDALONE_ONLY_KEYS): buildOnboardingPayload filters by setupMode so a
  // user who fills Sonarr credentials, goes back, and switches to standalone
  // doesn't POST the stale Sonarr keys (B16).

  const saveAndNext = async () => {
    setSaving(true)
    try {
      // Library-type step: apply the matching bundled scoring preset (if any)
      // and advance. Nothing from `values` needs persisting here.
      if (currentStepDef.id === 'library') {
        const presetName = libraryType ? LIBRARY_TYPE_PRESET[libraryType] : null
        if (presetName) {
          try {
            const preset = await getScoringPreset(presetName)
            await importScoringPreset(preset)
            toast(t('library_step.preset_applied', { preset: presetName }))
          } catch {
            toast(t('library_step.preset_failed'), 'error')
          }
        }
        setStep((s) => s + 1)
        return
      }

      // Performance step: apply the chosen scheduler profile. A re-run that
      // leaves the cards alone keeps the saved values.
      if (currentStepDef.id === 'performance') {
        const write = pickedProfile !== null || (!!setupStatus && !setupStatus.scheduler_profile)
        if (write && perfProfile) {
          try {
            await completeSetup(perfProfile as SetupProfile)
          } catch {
            toast(t('performance_step.apply_failed'), 'error')
            return
          }
        }
        setStep((s) => s + 1)
        return
      }

      if (currentStepDef.id === 'translation') {
        await translation.save()
        setStep((s) => s + 1)
        return
      }

      const toSave = buildOnboardingPayload(touchedValues(values, touched.current), setupMode)

      if (currentStepDef.id === 'standalone') {
        toSave.standalone_enabled = 'true'
        await updateConfig(toSave)
        // Save folders concurrently so one bad path doesn't block the rest (B11).
        const folderPayloads = standaloneFolders
          .filter((f) => f.path.trim() && !savedFolders.current.has(f.path.trim()))
          .map((folder) => saveWatchedFolder({
            path: folder.path.trim(),
            label: folder.label.trim(),
            media_type: 'auto',
            enabled: true,
          }).then(() => { savedFolders.current.add(folder.path.trim()) }))
        const folderResults = await Promise.allSettled(folderPayloads)
        const rejected = folderResults.filter((r): r is PromiseRejectedResult => r.status === 'rejected')
        if (rejected.length > 0) {
          // Show why (e.g. a folder outside the media folder), not just how many.
          toast(apiErrorMessage(rejected[0].reason, t('errors.folder_save', { count: rejected.length })), 'error')
        }
      } else if (Object.keys(toSave).length > 0) {
        await updateConfig(toSave)
      }

      if (currentStepDef.id === 'mediaservers' && msDirty.current) {
        await saveMediaServerInstances(msInstances)
      }

      setStep((s) => s + 1)
    } catch (err) {
      // Say why (e.g. "Invalid URL for ollama_url: …"), not just that it failed.
      toast(apiErrorMessage(err, t('errors.save_failed')), 'error')
    } finally {
      setSaving(false)
    }
  }

  // Inline connection test for arr-step credentials. Sonarr/Radarr have a
  // dedicated `/instances/test` endpoint that accepts {url, api_key} so we can
  // validate without persisting the value first.
  const runConnectionTest = async (which: 'sonarr' | 'radarr') => {
    const url = which === 'sonarr' ? values.sonarr_url : values.radarr_url
    const api_key = which === 'sonarr' ? values.sonarr_api_key : values.radarr_api_key
    if (!url || !api_key) return
    setTesting(which)
    try {
      const fn = which === 'sonarr' ? testSonarrInstance : testRadarrInstance
      const result = await fn({ url, api_key })
      toast(`${which}: ${result.message || (result.healthy ? 'OK' : 'Error')}`, result.healthy ? 'success' : 'error')
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      toast(`${which}: ${msg}`, 'error')
    } finally {
      setTesting(null)
    }
  }

  // TMDB/TVDB tests require the key to be persisted first (the backend test_fn
  // looks up the client from saved config). Persist then test.
  const runApiKeyTest = async (service: 'tmdb' | 'tvdb') => {
    const key = service === 'tmdb' ? values.tmdb_api_key : values.tvdb_api_key
    if (!key) return
    setTesting(service)
    try {
      await updateConfig({ [`${service}_api_key`]: key })
      const result = await testApiKey(service)
      toast(`${service}: ${result.message}`, result.success ? 'success' : 'error')
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      toast(`${service}: ${msg}`, 'error')
    } finally {
      setTesting(null)
    }
  }

  const startScan = async () => {
    try {
      if (setupMode === 'standalone') {
        await triggerStandaloneScan()
        setScanStarted(true)
        toast(t('scan_step.standalone_scan_started'))
      } else {
        const { refreshWanted } = await import('@/api/client')
        await refreshWanted()
        setScanStarted(true)
        toast(t('scan_step.wanted_scan_started'))
      }
    } catch {
      toast(t('scan_step.scan_failed'), 'error')
    }
  }

  const finish = async () => {
    try {
      await completeOnboarding()
      clearOnboardingPending()
      // The app shell decides from these caches; stale ones would send the user
      // straight back here or open the scheduler modal on the dashboard.
      queryClient.setQueryData(['onboarding', 'status'], (old: object | undefined) => old && { ...old, completed: true })
      queryClient.setQueryData(['system', 'setup', 'status'], (old: object | undefined) => old && { ...old, wizard_completed: true })
      navigate('/')
    } catch {
      // Don't swallow — user needs to know finalisation failed so they can retry (B6).
      toast(t('errors.complete_failed'), 'error')
    }
  }

  // The payload drops the keys of the other mode, so nothing has to be cleared
  // here when the user switches (B16).
  const chooseSetupMode = (mode: 'arr' | 'standalone') => {
    setSetupMode(mode)
    setStep(1)
  }

  // Media server helpers
  const addMediaServer = (serverType: MediaServerType) => {
    const newInst: MediaServerInstance = {
      type: serverType.name,
      name: serverType.display_name,
      enabled: true,
    }
    for (const field of serverType.config_fields) {
      newInst[field.key] = field.default ?? ''
    }
    msDirty.current = true
    msInstanceIds.current = [...msInstanceIds.current, nextUid()]
    setMsInstances((prev) => [...prev, newInst])
  }

  const updateMsField = (idx: number, key: string, value: unknown) => {
    msDirty.current = true
    setMsInstances((prev) => {
      const updated = [...prev]
      updated[idx] = { ...updated[idx], [key]: value }
      return updated
    })
  }

  const removeMsInstance = (idx: number) => {
    msDirty.current = true
    const removedId = msInstanceIds.current[idx]
    msInstanceIds.current = msInstanceIds.current.filter((_, i) => i !== idx)
    setMsInstances((prev) => prev.filter((_, i) => i !== idx))
    // Clean up companion state keyed by the removed uid so leftover entries
    // don't bleed onto a future row with the same array index (N1).
    if (removedId) {
      setMsTestResults((prev) => {
        const next = { ...prev }
        delete next[removedId]
        return next
      })
      setMsShowPasswords((prev) => {
        const next: Record<string, boolean> = {}
        for (const [k, v] of Object.entries(prev)) {
          if (!k.startsWith(`${removedId}-`)) next[k] = v
        }
        return next
      })
    }
  }

  const testMsInstance = async (idx: number) => {
    const inst = msInstances[idx]
    const uid = msInstanceIds.current[idx]
    if (!uid) return
    setMsTestResults((prev) => ({ ...prev, [uid]: 'testing' }))
    try {
      const result = await testMediaServer(inst as Record<string, unknown>)
      setMsTestResults((prev) => ({ ...prev, [uid]: result }))
      if (result.healthy) {
        toast(`${inst.name}: ${t('mediaservers_step.connection_successful')}`)
      } else {
        toast(`${inst.name}: ${result.message}`, 'error')
      }
    } catch {
      setMsTestResults((prev) => ({ ...prev, [uid]: { healthy: false, message: t('mediaservers_step.test_failed') } }))
      toast(`${inst.name}: ${t('mediaservers_step.test_failed')}`, 'error')
    }
  }

  // Helper that resolves a `values` key to a controlled-input prop pair, so
  // each <Field /> only needs to know its target key once.
  const fieldFor = (keyName: keyof typeof values) => ({
    value: values[keyName] ?? '',
    onChange: (v: string) => set(keyName, v),
    ...(stored.includes(keyName) ? { placeholder: t('translation_step.stored') } : {}),
  })

  const languageName = (code: string) => tc(`language_names.${code}`)
  const editStep = (id: string) => setStep(visibleSteps.findIndex((s) => s.id === id))
  const providerKeys = (['opensubtitles', 'jimaku', 'subdl'] as const)
    .filter((p) => values[`${p}_api_key`] || stored.includes(`${p}_api_key`))
    .map((p) => ({ opensubtitles: 'OpenSubtitles', jimaku: 'Jimaku', subdl: 'SubDL' })[p])
  const searchOn = values.automation_enabled === 'true'
  const translationName = translation.enabled
    ? translation.backend?.display_name ?? translation.name
    : t('summary.off')
  const summaryItems = [
    { step: 'mode', label: t('steps.mode'), value: t(setupMode === 'standalone' ? 'mode_step.standalone_title' : 'mode_step.arr_title') },
    { step: 'language', label: t('steps.language'), value: `${languageName(values.target_language)} (${t('summary.source', { language: languageName(values.source_language) })})` },
    { step: 'providers', label: t('steps.providers'), value: providerKeys.length > 0 ? providerKeys.join(', ') : t('summary.no_keys') },
    {
      step: 'automation',
      label: t('steps.automation'),
      value: [
        searchOn ? t('summary.search_every', { count: Number(values.search_interval_hours) }) : t('summary.search_off'),
        t(values.upgrade_enabled === 'true' ? 'summary.upgrades_on' : 'summary.upgrades_off'),
      ].join(', '),
    },
    { step: 'translation', label: t('steps.translation'), value: translationName },
    { step: 'performance', label: t('steps.performance'), value: perfProfile && perfProfile !== 'custom' ? t(`performance_step.${perfProfile}_title`) : t('summary.custom') },
  ]
  const nextLines = nextSteps(values, translation.enabled ? translationName : null)
    .map(({ key, params }) => t(key, params ?? {}))

  const nextBlocked = currentStepDef.id === 'mode'
    || configLoading
    || (currentStepDef.id === 'library' && !libraryType)
    || (currentStepDef.id === 'translation' && (!['ready', 'error'].includes(translation.loadState) || !translation.complete))
    || (currentStepDef.id === 'performance' && setupLoading)

  return (
    <div className="min-h-screen flex items-center justify-center p-6" style={{ backgroundColor: 'var(--bg-primary)' }}>
      {/* Shared "form" width tier, not a bespoke max-w-xl: the wizard carries
          real content (library type, scheduler profile) that was cramped into
          576px on any desktop screen. */}
      <div className="w-full max-w-form space-y-6">
        {/* Header */}
        <div className="text-center space-y-2">
          <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>
            {t('welcome.title')}
          </h1>
          <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>
            {t('welcome.subtitle')}
          </p>
        </div>

        {/* Progress (N5 — semantic progressbar for assistive tech) */}
        <div
          className="flex items-center gap-1"
          role="progressbar"
          aria-valuenow={step + 1}
          aria-valuemin={1}
          aria-valuemax={visibleSteps.length}
          aria-label={t('step_info', { step: step + 1, total: visibleSteps.length })}
        >
          {visibleSteps.map((s, i) => (
            <div key={s.id} className="flex-1 flex items-center gap-1">
              <div
                className="h-1.5 flex-1 rounded-full transition-all duration-300"
                style={{
                  backgroundColor: i <= step ? 'var(--accent)' : 'var(--border)',
                }}
              />
            </div>
          ))}
        </div>

        {/* Step Content */}
        <div
          className="rounded-lg p-6 space-y-5"
          style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}
        >
          <div className="flex items-center gap-3">
            {(() => {
              const Icon = currentStepDef.icon
              return <Icon size={20} style={{ color: 'var(--accent)' }} />
            })()}
            <div>
              <h2 className="text-lg font-semibold" style={{ color: 'var(--text-primary)' }}>
                {t(currentStepDef.titleKey)}
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                {t('step_info', { step: step + 1, total: visibleSteps.length })} &mdash; {t(currentStepDef.descKey)}
              </p>
            </div>
          </div>

          {currentStepDef.id === 'mode' && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {/* Sonarr / Radarr Mode card */}
                <button
                  onClick={() => chooseSetupMode('arr')}
                  className="rounded-lg p-4 text-left space-y-2 transition-all duration-200"
                  style={{
                    backgroundColor: 'var(--bg-primary)',
                    border: setupMode === 'arr' ? '2px solid var(--accent)' : '1px solid var(--border)',
                  }}
                  onMouseEnter={(e) => { if (setupMode !== 'arr') e.currentTarget.style.borderColor = 'var(--accent-dim)' }}
                  onMouseLeave={(e) => { if (setupMode !== 'arr') e.currentTarget.style.borderColor = 'var(--border)' }}
                >
                  <div className="flex items-center justify-between">
                    <Server size={20} style={{ color: 'var(--accent)' }} />
                    {setupMode === 'arr' && <CheckCircle size={16} style={{ color: 'var(--accent)' }} />}
                  </div>
                  <div className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {t('mode_step.arr_title')}
                  </div>
                  <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {t('mode_step.arr_description')}
                  </div>
                </button>

                {/* Standalone Mode card */}
                <button
                  onClick={() => chooseSetupMode('standalone')}
                  className="rounded-lg p-4 text-left space-y-2 transition-all duration-200"
                  style={{
                    backgroundColor: 'var(--bg-primary)',
                    border: setupMode === 'standalone' ? '2px solid var(--accent)' : '1px solid var(--border)',
                  }}
                  onMouseEnter={(e) => { if (setupMode !== 'standalone') e.currentTarget.style.borderColor = 'var(--accent-dim)' }}
                  onMouseLeave={(e) => { if (setupMode !== 'standalone') e.currentTarget.style.borderColor = 'var(--border)' }}
                >
                  <div className="flex items-center justify-between">
                    <FolderOpen size={20} style={{ color: 'var(--accent)' }} />
                    {setupMode === 'standalone' && <CheckCircle size={16} style={{ color: 'var(--accent)' }} />}
                  </div>
                  <div className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {t('mode_step.standalone_title')}
                  </div>
                  <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {t('mode_step.standalone_description')}
                  </div>
                </button>
              </div>
            </div>
          )}

          {currentStepDef.id === 'library' && (
            <div className="space-y-4">
              <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>
                {t('library_step.question')}
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {([
                  { type: 'anime' as const, icon: Sparkles },
                  { type: 'movies' as const, icon: Clapperboard },
                  { type: 'mixed' as const, icon: Library },
                ]).map(({ type, icon: TypeIcon }) => (
                  <button
                    key={type}
                    data-testid={`library-type-${type}`}
                    onClick={() => setLibraryType(type)}
                    className="rounded-lg p-4 text-left space-y-2 transition-all duration-200"
                    style={{
                      backgroundColor: 'var(--bg-primary)',
                      border: libraryType === type ? '2px solid var(--accent)' : '1px solid var(--border)',
                    }}
                  >
                    <div className="flex items-center justify-between">
                      <TypeIcon size={20} style={{ color: 'var(--accent)' }} />
                      {libraryType === type && <CheckCircle size={16} style={{ color: 'var(--accent)' }} />}
                    </div>
                    <div className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                      {t(`library_step.${type}_title`)}
                    </div>
                    <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {t(`library_step.${type}_description`)}
                    </div>
                  </button>
                ))}
              </div>
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                {t('library_step.help')}
              </p>
            </div>
          )}

          {currentStepDef.id === 'performance' && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {(['light', 'balanced', 'aggressive'] as const).map((profile) => {
                  const recommended = benchmark?.recommended_profile === profile
                  const selected = perfProfile === profile
                  return (
                    <button
                      key={profile}
                      data-testid={`perf-profile-${profile}`}
                      onClick={() => setPickedProfile(profile)}
                      aria-pressed={selected}
                      className="rounded-lg p-4 text-left space-y-2 transition-all duration-200"
                      style={{
                        backgroundColor: 'var(--bg-primary)',
                        border: selected ? '2px solid var(--accent)' : '1px solid var(--border)',
                      }}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                          {t(`performance_step.${profile}_title`)}
                        </span>
                        {recommended && (
                          <span
                            className="text-[10px] font-semibold rounded-full px-1.5 py-0.5 shrink-0"
                            style={{ backgroundColor: 'var(--accent)', color: '#fff' }}
                          >
                            {t('performance_step.recommended')}
                          </span>
                        )}
                      </div>
                      <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                        {t(`performance_step.${profile}_description`)}
                      </div>
                    </button>
                  )
                })}
              </div>
              {benchmark && (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  {t('performance_step.detected', { cpu: benchmark.cpu_count, ram: benchmark.ram_gb })}
                </p>
              )}
            </div>
          )}

          {currentStepDef.id === 'arr' && (
            <div className="space-y-4">
              <Field label={t('arr_step.sonarr_url')} {...fieldFor('sonarr_url')} placeholder="http://localhost:8989" />
              <Field label={t('arr_step.sonarr_api_key')} type="password" {...fieldFor('sonarr_api_key')} />
              <button
                type="button"
                onClick={() => runConnectionTest('sonarr')}
                disabled={!values.sonarr_url || !values.sonarr_api_key || testing === 'sonarr'}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium transition-all duration-150 disabled:opacity-50"
                style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)', backgroundColor: 'var(--bg-primary)' }}
              >
                {testing === 'sonarr' ? <Loader2 size={12} className="animate-spin" /> : <TestTube size={12} />}
                {t('arr_step.test_sonarr')}
              </button>
              <Field label={t('arr_step.radarr_url')} {...fieldFor('radarr_url')} placeholder="http://localhost:7878" />
              <Field label={t('arr_step.radarr_api_key')} type="password" {...fieldFor('radarr_api_key')} />
              <button
                type="button"
                onClick={() => runConnectionTest('radarr')}
                disabled={!values.radarr_url || !values.radarr_api_key || testing === 'radarr'}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium transition-all duration-150 disabled:opacity-50"
                style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)', backgroundColor: 'var(--bg-primary)' }}
              >
                {testing === 'radarr' ? <Loader2 size={12} className="animate-spin" /> : <TestTube size={12} />}
                {t('arr_step.test_radarr')}
              </button>
            </div>
          )}

          {currentStepDef.id === 'standalone' && (
            <div className="space-y-4">
              <Field label={t('standalone_step.tmdb_api_key')} type="password" {...fieldFor('tmdb_api_key')} />
              <button
                type="button"
                onClick={() => runApiKeyTest('tmdb')}
                disabled={!values.tmdb_api_key || testing === 'tmdb'}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium transition-all duration-150 disabled:opacity-50"
                style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)', backgroundColor: 'var(--bg-primary)' }}
              >
                {testing === 'tmdb' ? <Loader2 size={12} className="animate-spin" /> : <TestTube size={12} />}
                {t('standalone_step.test_tmdb')}
              </button>
              <Field label={t('standalone_step.tvdb_api_key')} type="password" {...fieldFor('tvdb_api_key')} />
              <button
                type="button"
                onClick={() => runApiKeyTest('tvdb')}
                disabled={!values.tvdb_api_key || testing === 'tvdb'}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium transition-all duration-150 disabled:opacity-50"
                style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)', backgroundColor: 'var(--bg-primary)' }}
              >
                {testing === 'tvdb' ? <Loader2 size={12} className="animate-spin" /> : <TestTube size={12} />}
                {t('standalone_step.test_tvdb')}
              </button>
              <div className="space-y-2">
                <label className="block text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
                  {t('standalone_step.media_folders')}
                </label>
                {standaloneFolders.map((folder, idx) => (
                  <div key={idx} className="flex items-center gap-2">
                    <input
                      type="text"
                      value={folder.path}
                      onChange={(e) => {
                        const updated = [...standaloneFolders]
                        updated[idx] = { ...updated[idx], path: e.target.value }
                        setStandaloneFolders(updated)
                      }}
                      placeholder="/path/to/media"
                      className="flex-1 px-3 py-2 rounded-md text-sm focus:outline-none"
                      style={{ ...inputStyle, fontFamily: 'var(--font-mono)' }}
                    />
                    <button
                      onClick={() => setStandaloneFolders((prev) => prev.filter((_, i) => i !== idx))}
                      className="p-1.5 rounded transition-colors"
                      style={{ color: 'var(--text-muted)' }}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={newFolderPath}
                    onChange={(e) => setNewFolderPath(e.target.value)}
                    placeholder="/path/to/media"
                    className="flex-1 px-3 py-2 rounded-md text-sm focus:outline-none"
                    style={{ ...inputStyle, fontFamily: 'var(--font-mono)' }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && newFolderPath.trim()) {
                        setStandaloneFolders((prev) => [...prev, { path: newFolderPath.trim(), label: '' }])
                        setNewFolderPath('')
                      }
                    }}
                  />
                  <button
                    onClick={() => {
                      if (newFolderPath.trim()) {
                        setStandaloneFolders((prev) => [...prev, { path: newFolderPath.trim(), label: '' }])
                        setNewFolderPath('')
                      }
                    }}
                    className="flex items-center gap-1.5 px-3 py-2 rounded-md text-sm font-medium transition-all duration-150"
                    style={{ color: 'var(--accent)', border: '1px solid var(--accent-dim)' }}
                  >
                    <Plus size={14} />
                    {t('common:actions.add')}
                  </button>
                </div>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  {t('standalone_step.media_folders_help')}
                </p>
              </div>
            </div>
          )}

          {currentStepDef.id === 'pathmapping' && (
            <div className="space-y-4">
              <Field
                label={t('pathmapping_step.label')}
                placeholder={t('pathmapping_step.placeholder')}
                {...fieldFor('path_mapping')}
              />
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                {t('pathmapping_step.help')}
              </p>
            </div>
          )}

          {currentStepDef.id === 'language' && (
            <div className="space-y-4">
              <div className="space-y-1.5">
                <label className="block text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
                  {t('language_step.target_language')}
                </label>
                <select
                  value={values.target_language}
                  // Sync the display-name alongside the code (B3). The two were
                  // independent state keys; if only the code changed the cached
                  // name would drift (target_language='fr', name='German').
                  onChange={(e) => {
                    const code = e.target.value
                    change({
                      target_language: code,
                      target_language_name: tc(`language_names.${code}`).replace(/\s*\([a-z]+\)\s*$/, ''),
                    })
                  }}
                  className="w-full px-3 py-2 rounded-md text-sm focus:outline-none"
                  style={inputStyle}
                >
                  {withSaved(TARGET_LANG_CODES, values.target_language).map((code) => (
                    <option key={code} value={code}>{tc(`language_names.${code}`)}</option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <label className="block text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
                  {t('language_step.source_language')}
                </label>
                <select
                  value={values.source_language}
                  onChange={(e) => {
                    const code = e.target.value
                    change({
                      source_language: code,
                      source_language_name: tc(`language_names.${code}`).replace(/\s*\([a-z]+\)\s*$/, ''),
                    })
                  }}
                  className="w-full px-3 py-2 rounded-md text-sm focus:outline-none"
                  style={inputStyle}
                >
                  {withSaved(SOURCE_LANG_CODES, values.source_language).map((code) => (
                    <option key={code} value={code}>{tc(`language_names.${code}`)}</option>
                  ))}
                </select>
              </div>
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                {t('language_step.help')}
              </p>
            </div>
          )}

          {currentStepDef.id === 'providers' && (
            <div className="space-y-4">
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                {t('providers_step.info')}
              </p>
              <Field label={t('providers_step.opensubtitles_api_key')} type="password" {...fieldFor('opensubtitles_api_key')} />
              <Field label={t('providers_step.jimaku_api_key')} type="password" {...fieldFor('jimaku_api_key')} />
              <Field label={t('providers_step.subdl_api_key')} type="password" {...fieldFor('subdl_api_key')} />
            </div>
          )}

          {currentStepDef.id === 'automation' && (
            <div className="space-y-4">
              {/* Automatic subtitle search toggle */}
              <div
                className="flex items-start gap-3 p-3 rounded-lg"
                style={{ backgroundColor: 'var(--bg-primary)', border: '1px solid var(--border)' }}
              >
                <input
                  type="checkbox"
                  id="automation_enabled"
                  checked={values.automation_enabled === 'true'}
                  onChange={(e) => set('automation_enabled', e.target.checked ? 'true' : 'false')}
                  className="mt-0.5 h-4 w-4 rounded"
                  style={{ accentColor: 'var(--accent)' }}
                />
                <div className="flex-1 space-y-1">
                  <label htmlFor="automation_enabled" className="block text-sm font-medium cursor-pointer" style={{ color: 'var(--text-primary)' }}>
                    {t('automation_step.auto_search_label')}
                  </label>
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    {t('automation_step.auto_search_description')}
                  </p>
                </div>
              </div>

              {/* Interval select — only shown when automation enabled */}
              {values.automation_enabled === 'true' && (
                <div className="space-y-1.5">
                  <label className="block text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
                    {t('automation_step.interval_label')}
                  </label>
                  <select
                    data-testid="search-interval"
                    value={values.search_interval_hours}
                    onChange={(e) => set('search_interval_hours', e.target.value)}
                    className="w-full px-3 py-2 rounded-md text-sm focus:outline-none"
                    style={inputStyle}
                  >
                    {withSaved(INTERVAL_HOURS, values.search_interval_hours).map((h) => (
                      <option key={h} value={h}>
                        {INTERVAL_HOURS.includes(h) ? t(`automation_step.interval_${h}h`) : t('automation_step.interval_other', { count: Number(h) })}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {/* Upgrade existing subtitles toggle */}
              <div
                className="flex items-start gap-3 p-3 rounded-lg"
                style={{ backgroundColor: 'var(--bg-primary)', border: '1px solid var(--border)' }}
              >
                <input
                  type="checkbox"
                  id="upgrade_enabled"
                  checked={values.upgrade_enabled === 'true'}
                  onChange={(e) => set('upgrade_enabled', e.target.checked ? 'true' : 'false')}
                  className="mt-0.5 h-4 w-4 rounded"
                  style={{ accentColor: 'var(--accent)' }}
                />
                <div className="flex-1 space-y-1">
                  <label htmlFor="upgrade_enabled" className="block text-sm font-medium cursor-pointer" style={{ color: 'var(--text-primary)' }}>
                    {t('automation_step.upgrade_label')}
                  </label>
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    {t('automation_step.upgrade_description')}
                  </p>
                </div>
              </div>

              <AutomationOverview values={values} onChange={set} />

              {/* Info box */}
              <div
                className="flex items-start gap-2 p-3 rounded-lg text-xs"
                style={{ backgroundColor: 'var(--accent-bg)', border: '1px solid var(--accent-dim)', color: 'var(--text-secondary)' }}
              >
                <Zap size={12} className="mt-0.5 shrink-0" style={{ color: 'var(--accent)' }} />
                <span>{t('automation_step.settings_hint')}</span>
              </div>
            </div>
          )}

          {currentStepDef.id === 'translation' && (
            <TranslationStep
              setup={translation}
              source={languageName(values.source_language)}
              target={languageName(values.target_language)}
            />
          )}

          {currentStepDef.id === 'mediaservers' && (
            <div className="space-y-4">
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                {t('mediaservers_step.info')}
              </p>

              {/* Type selection buttons */}
              <div className="flex flex-wrap gap-2">
                {msTypes.map((t) => (
                  <button
                    key={t.name}
                    onClick={() => addMediaServer(t)}
                    className="flex items-center gap-1.5 px-3 py-2 rounded-md text-sm font-medium transition-all duration-150"
                    style={{
                      border: '1px solid var(--accent-dim)',
                      color: 'var(--accent)',
                      backgroundColor: 'var(--accent-bg)',
                    }}
                  >
                    <Plus size={14} />
                    {t.display_name}
                  </button>
                ))}
              </div>

              {/* Configured instances */}
              {msInstances.map((inst, idx) => {
                const typeInfo = msTypes.find((t) => t.name === inst.type)
                const uid = msInstanceIds.current[idx] ?? `idx-${idx}`
                const testResult = msTestResults[uid]

                return (
                  <div
                    key={uid}
                    className="rounded-lg p-4 space-y-3"
                    style={{ backgroundColor: 'var(--bg-primary)', border: '1px solid var(--border)' }}
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                          {inst.name}
                        </span>
                        <span
                          className="px-2 py-0.5 rounded-full text-[10px] font-medium"
                          style={{ backgroundColor: 'var(--accent-bg)', color: 'var(--accent)' }}
                        >
                          {typeInfo?.display_name ?? inst.type}
                        </span>
                      </div>
                      <button
                        onClick={() => removeMsInstance(idx)}
                        className="p-1 rounded transition-colors"
                        style={{ color: 'var(--text-muted)' }}
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>

                    {/* Name */}
                    <input
                      type="text"
                      value={String(inst.name ?? '')}
                      onChange={(e) => updateMsField(idx, 'name', e.target.value)}
                      placeholder={t('mediaservers_step.server_name')}
                      className="w-full px-2.5 py-1.5 rounded text-sm focus:outline-none"
                      style={inputStyle}
                    />

                    {/* Dynamic config fields */}
                    {typeInfo?.config_fields.map((field) => {
                      const pwKey = `${uid}-${field.key}`
                      return (
                        <div key={field.key} className="space-y-1">
                          <label className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                            {serverText(field.label)} {field.required && <span style={{ color: 'var(--error)' }}>*</span>}
                          </label>
                          <div className="flex items-center gap-1.5">
                            <input
                              type={field.type === 'password' && !msShowPasswords[pwKey] ? 'password' : 'text'}
                              value={String(inst[field.key] ?? '')}
                              onChange={(e) => updateMsField(idx, field.key, e.target.value)}
                              placeholder={field.default || (field.required ? t('mediaservers_step.required') : t('mediaservers_step.optional'))}
                              autoComplete={field.type === 'password' ? 'new-password' : 'off'}
                              spellCheck={false}
                              className="flex-1 px-2.5 py-1.5 rounded text-sm focus:outline-none"
                              style={inputStyle}
                            />
                            {field.type === 'password' && (
                              <button
                                onClick={() => setMsShowPasswords((p) => ({ ...p, [pwKey]: !p[pwKey] }))}
                                className="p-1.5 rounded"
                                style={{ border: '1px solid var(--border)', color: 'var(--text-muted)', backgroundColor: 'var(--bg-primary)' }}
                              >
                                {msShowPasswords[pwKey] ? <EyeOff size={12} /> : <Eye size={12} />}
                              </button>
                            )}
                          </div>
                        </div>
                      )
                    })}

                    {/* Test button and result */}
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => testMsInstance(idx)}
                        className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium transition-all duration-150"
                        style={{
                          border: '1px solid var(--border)',
                          color: 'var(--text-secondary)',
                          backgroundColor: 'var(--bg-surface)',
                        }}
                      >
                        {testResult === 'testing' ? (
                          <Loader2 size={12} className="animate-spin" />
                        ) : (
                          <TestTube size={12} />
                        )}
                        {t('common:actions.test')}
                      </button>
                      {testResult && testResult !== 'testing' && (
                        <span className="text-xs" style={{ color: testResult.healthy ? 'var(--success)' : 'var(--error)' }}>
                          {testResult.healthy ? 'OK' : 'Error'}: {testResult.message}
                        </span>
                      )}
                    </div>
                  </div>
                )
              })}

              {msInstances.length === 0 && msTypes.length === 0 && !msTypesError && (
                <div className="text-center py-4">
                  <Loader2 size={16} className="animate-spin mx-auto" style={{ color: 'var(--accent)' }} />
                </div>
              )}
              {msTypesError && (
                <div
                  className="flex items-center gap-2 p-3 rounded-lg text-xs"
                  style={{ backgroundColor: 'var(--error-bg, var(--bg-primary))', border: '1px solid var(--error)' }}
                >
                  <AlertCircle size={14} style={{ color: 'var(--error)' }} />
                  <span className="flex-1" style={{ color: 'var(--text-primary)' }}>
                    {t('mediaservers_step.types_load_failed')}
                  </span>
                  <button
                    type="button"
                    onClick={loadMsTypes}
                    className="px-2 py-1 rounded text-xs"
                    style={{ border: '1px solid var(--border)', color: 'var(--text-primary)', backgroundColor: 'var(--bg-primary)' }}
                  >
                    {tc('actions.retry')}
                  </button>
                </div>
              )}
            </div>
          )}

          {currentStepDef.id === 'scan' && (
            <div className="space-y-4 text-center">
              <SetupSummary items={summaryItems} next={nextLines} onEdit={editStep} />
              {translation.enabled && translation.name && (
                <ProfileBackendNotice chosen={translation.name} chosenLabel={translationName} />
              )}
              <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>
                {t('scan_step.info')}
              </p>
              {!scanStarted ? (
                <button
                  onClick={startScan}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-md text-sm font-medium text-white"
                  style={{ backgroundColor: 'var(--accent)' }}
                >
                  <Play size={16} />
                  {t('scan_step.start_scan')}
                </button>
              ) : (
                <div className="flex items-center justify-center gap-2" style={{ color: 'var(--success)' }}>
                  <CheckCircle size={18} />
                  <span className="text-sm font-medium">{t('scan_step.scan_started')}</span>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Navigation */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1">
            {step > 0 && (
              <button
                onClick={() => setStep((s) => s - 1)}
                className="flex items-center gap-1.5 px-3 py-2 rounded-md text-sm"
                style={{ color: 'var(--text-muted)' }}
              >
                <ArrowLeft size={14} />
                {t('navigation.back')}
              </button>
            )}
            {!statusLoading && !firstRun && (
              <button
                onClick={() => navigate('/settings/general')}
                className="px-3 py-2 rounded-md text-sm"
                style={{ color: 'var(--text-muted)' }}
              >
                {t('navigation.cancel')}
              </button>
            )}
          </div>

          {step < visibleSteps.length - 1 ? (
            <button
              onClick={saveAndNext}
              disabled={saving || nextBlocked}
              className="flex items-center gap-1.5 px-4 py-2 rounded-md text-sm font-medium text-white"
              style={{ backgroundColor: nextBlocked ? 'var(--text-muted)' : 'var(--accent)' }}
            >
              {saving ? <Loader2 size={14} className="animate-spin" /> : null}
              {currentStepDef.id === 'mediaservers' ? (msInstances.length > 0 ? t('navigation.save_next') : t('navigation.skip')) : t('navigation.next')}
              <ArrowRight size={14} />
            </button>
          ) : (
            <button
              onClick={finish}
              className="flex items-center gap-1.5 px-4 py-2 rounded-md text-sm font-medium text-white"
              style={{ backgroundColor: 'var(--success)' }}
            >
              <CheckCircle size={14} />
              {t('navigation.finish')}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
