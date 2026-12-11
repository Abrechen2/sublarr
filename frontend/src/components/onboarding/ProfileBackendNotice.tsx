/** A profile with its own translation backend overrides the default chosen in
 *  the wizard. Whether someone picked it or it is the old built-in 'ollama'
 *  cannot be told apart, so the user decides. */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLanguageProfiles, updateLanguageProfile } from '@/api/client'
import { toast } from '@/components/shared/Toast'
import { apiErrorMessage } from '@/lib/apiError'
import type { LanguageProfile } from '@/lib/types'

export function ProfileBackendNotice({ chosen, chosenLabel }: { chosen: string; chosenLabel: string }) {
  const { t } = useTranslation('onboarding')
  const [profile, setProfile] = useState<LanguageProfile>()

  const load = async () => {
    try {
      const profiles = await getLanguageProfiles()
      // The backend falls back to the oldest profile when none is marked.
      setProfile(profiles.find((p) => p.is_default) ?? [...profiles].sort((a, b) => a.id - b.id)[0])
    } catch {
      toast(t('summary.profile_check_failed'), 'error')
    }
  }

  useEffect(() => {
    void load()
  }, [])

  if (!profile?.translation_backend || profile.translation_backend === chosen) return null

  const applyChosen = async () => {
    try {
      // Empty means: follow the default backend.
      await updateLanguageProfile(profile.id, { translation_backend: '', fallback_chain: [] })
      await load()
    } catch (err) {
      toast(apiErrorMessage(err, t('errors.save_failed')), 'error')
    }
  }

  return (
    <div
      className="p-3 rounded-lg text-xs text-left space-y-2"
      style={{ border: '1px solid var(--warning, var(--accent))', color: 'var(--text-secondary)' }}
    >
      <p>
        {t('summary.profile_backend', { profile: profile.name, current: profile.translation_backend, chosen: chosenLabel })}
      </p>
      <button type="button" onClick={() => void applyChosen()} className="underline" style={{ color: 'var(--accent)' }}>
        {t('summary.use_backend', { chosen: chosenLabel })}
      </button>
    </div>
  )
}
