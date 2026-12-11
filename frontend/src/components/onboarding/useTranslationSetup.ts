/** State of the wizard's translation step: off by default, else one registered
 *  backend with the fields it declares. A re-run shows the saved setup and
 *  writes backend fields only when the user edited them. */
import { useEffect, useState } from 'react'
import { getBackendConfig, getBackends, getConfig, saveBackendConfig, testBackend, updateConfig } from '@/api/client'
import type { BackendConfig, BackendConfigField, BackendHealthResult, TranslationBackendInfo } from '@/types/translation'

// What the API sends instead of a stored password; never written back.
const MASKED = '***'
// The config endpoint refuses a loopback ollama_url.
const LOOPBACK_URL = /^https?:\/\/(localhost|127\.|\[::1\])/
// Ollama settings from before backends had their own entries.
const LEGACY_OLLAMA: Record<string, string> = { url: 'ollama_url', model: 'ollama_model' }

type LoadState = 'idle' | 'loading' | 'ready' | 'error'

export function useTranslationSetup(active: boolean) {
  const [loadState, setLoadState] = useState<LoadState>('idle')
  const [backends, setBackends] = useState<TranslationBackendInfo[]>([])
  const [config, setConfig] = useState<Record<string, unknown>>({})
  const [enabled, setEnabledState] = useState(false)
  const [name, setName] = useState('')
  const [saved, setSaved] = useState<BackendConfig>({})
  const [edits, setEdits] = useState<BackendConfig>({})
  const [touched, setTouched] = useState(false)

  const backend = backends.find((b) => b.name === name)

  const loadSaved = async (backendName: string, all: Record<string, unknown>) => {
    const stored = await getBackendConfig(backendName)
    if (backendName !== 'ollama' || Object.keys(stored).length > 0) return stored
    const legacy: BackendConfig = {}
    for (const [key, configKey] of Object.entries(LEGACY_OLLAMA)) {
      if (all[configKey]) legacy[key] = String(all[configKey])
    }
    return legacy
  }

  const load = async () => {
    setLoadState('loading')
    try {
      const [list, current] = await Promise.all([getBackends(), getConfig()])
      const on = String(current.translation_enabled) === 'true'
      const chosen = on ? String(current.translation_default_backend ?? '') : ''
      const stored = chosen ? await loadSaved(chosen, current) : {}
      setBackends(list.backends)
      setConfig(current)
      setEnabledState(on)
      setName(chosen)
      setSaved(stored)
      setLoadState('ready')
    } catch {
      setLoadState('error')
    }
  }

  useEffect(() => {
    if (active && loadState === 'idle') void load()
  }, [active, loadState])

  const setEnabled = (on: boolean) => {
    setTouched(true)
    setEnabledState(on)
  }

  const select = async (backendName: string) => {
    setTouched(true)
    setName(backendName)
    setSaved({})
    setEdits({})
    try {
      setSaved(await loadSaved(backendName, config))
    } catch {
      // Nothing stored that we could show; the fields stay empty.
    }
  }

  const setField = (key: string, value: string) => {
    setTouched(true)
    setEdits((prev) => ({ ...prev, [key]: value }))
  }

  const fieldValue = (field: BackendConfigField) => {
    const value = edits[field.key] ?? saved[field.key] ?? ''
    return value === MASKED ? '' : value
  }

  const isStored = (key: string) => saved[key] === MASKED

  const missing = (backend?.config_fields ?? []).filter(
    (f) => f.required && !f.default && !edits[f.key] && !saved[f.key],
  )
  const complete = !enabled || (!!backend && missing.length === 0)

  const persistFields = async () => {
    if (Object.keys(edits).length === 0) return
    const merged = Object.fromEntries(
      Object.entries({ ...saved, ...edits }).filter(([, v]) => v !== '' && v !== MASKED),
    )
    await saveBackendConfig(name, merged)
  }

  const test = async (): Promise<BackendHealthResult> => {
    if (name === 'ollama') {
      // The only backend that can be tested before it is saved.
      const values = Object.fromEntries((backend?.config_fields ?? []).map((f) => [f.key, fieldValue(f)]))
      return testBackend(name, { url: values.url, model: values.model })
    }
    await persistFields()
    return testBackend(name, undefined)
  }

  const save = async () => {
    // Settings that could not be read and were not touched stay as they are.
    if (loadState !== 'ready' && !touched) return
    if (!enabled) {
      await updateConfig({ translation_enabled: 'false' })
      return
    }
    await persistFields()
    const values: Record<string, string> = { translation_enabled: 'true', translation_default_backend: name }
    if (name === 'ollama') {
      // Other features still read the plain Ollama settings.
      for (const [key, configKey] of Object.entries(LEGACY_OLLAMA)) {
        if (edits[key] && !LOOPBACK_URL.test(edits[key])) values[configKey] = edits[key]
      }
    }
    await updateConfig(values)
  }

  return {
    loadState, retry: load, backends, backend, enabled, setEnabled, name, select,
    fieldValue, isStored, setField, complete, test, save,
  }
}

export type TranslationSetup = ReturnType<typeof useTranslationSetup>
