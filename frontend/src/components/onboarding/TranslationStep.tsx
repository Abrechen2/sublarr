import { serverText } from '@/lib/serverText'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Cpu, Loader2 } from 'lucide-react'
import { toast } from '@/components/shared/Toast'
import { apiErrorMessage } from '@/lib/apiError'
import type { BackendConfigField } from '@/types/translation'
import type { TranslationSetup } from './useTranslationSetup'

const inputStyle = {
  backgroundColor: 'var(--bg-primary)',
  border: '1px solid var(--border)',
  color: 'var(--text-primary)',
  fontFamily: 'var(--font-mono)',
  fontSize: '13px',
}

function BackendField({ field, setup }: { field: BackendConfigField; setup: TranslationSetup }) {
  const { t } = useTranslation('onboarding')
  const id = `translation-${field.key}`
  const value = setup.fieldValue(field)
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
        {serverText(field.label)}
        {field.required && <span style={{ color: 'var(--error)' }}> *</span>}
      </label>
      {field.type === 'checkbox' ? (
        <input
          id={id}
          type="checkbox"
          checked={(value || field.default) === 'true'}
          onChange={(e) => setup.setField(field.key, e.target.checked ? 'true' : 'false')}
          style={{ accentColor: 'var(--accent)' }}
        />
      ) : (
        <input
          id={id}
          type={field.type === 'textarea' ? 'text' : field.type}
          value={value}
          onChange={(e) => setup.setField(field.key, e.target.value)}
          placeholder={setup.isStored(field.key) ? t('translation_step.stored') : field.default}
          autoComplete={field.type === 'password' ? 'new-password' : 'off'}
          spellCheck={false}
          className="w-full px-3 py-2 rounded-md text-sm focus:outline-none"
          style={inputStyle}
        />
      )}
      {field.help && (
        <p className="text-xs" style={{ color: 'var(--text-muted)' }}>{serverText(field.help)}</p>
      )}
    </div>
  )
}

export function TranslationStep({ setup, source, target }: { setup: TranslationSetup; source: string; target: string }) {
  const { t } = useTranslation('onboarding')
  const [testing, setTesting] = useState(false)

  const runTest = async () => {
    setTesting(true)
    try {
      const result = await setup.test()
      if (result.healthy) toast(t('translation_step.connection_successful'))
      else toast(`${t('translation_step.connection_failed')}: ${result.message}`, 'error')
    } catch (err) {
      toast(apiErrorMessage(err, t('translation_step.test_failed')), 'error')
    } finally {
      setTesting(false)
    }
  }

  if (setup.loadState === 'idle' || setup.loadState === 'loading') {
    return <Loader2 size={16} className="animate-spin mx-auto" style={{ color: 'var(--accent)' }} />
  }

  const groups = [
    { key: 'local', items: setup.backends.filter((b) => b.is_local) },
    { key: 'cloud', items: setup.backends.filter((b) => !b.is_local) },
  ]
  const fields = setup.backend?.config_fields ?? []
  const required = fields.filter((f) => f.required)
  const optional = fields.filter((f) => !f.required)

  return (
    <div className="space-y-4">
      {setup.loadState === 'error' && (
        <div className="flex items-center gap-2 text-xs" style={{ color: 'var(--error)' }}>
          <span className="flex-1">{t('translation_step.load_failed')}</span>
          <button type="button" onClick={() => void setup.retry()} className="underline">
            {t('translation_step.retry')}
          </button>
        </div>
      )}
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
          {t('translation_step.question')}
        </legend>
        {([[false, 'no'], [true, 'yes']] as const).map(([value, key]) => (
          <label key={key} className="flex items-center gap-2 text-sm" style={{ color: 'var(--text-primary)' }}>
            <input
              type="radio"
              name="translation_enabled"
              checked={setup.enabled === value}
              onChange={() => setup.setEnabled(value)}
              style={{ accentColor: 'var(--accent)' }}
            />
            {t(`translation_step.${key}`)}
          </label>
        ))}
      </fieldset>

      {setup.enabled && (
        <>
          {groups.map((group) => group.items.length > 0 && (
            <div key={group.key} className="space-y-2">
              <div className="text-xs font-semibold" style={{ color: 'var(--text-secondary)' }}>
                {t(`translation_step.${group.key}`)}
              </div>
              <div className="flex flex-wrap gap-2">
                {group.items.map((b) => (
                  <button
                    key={b.name}
                    type="button"
                    aria-pressed={setup.name === b.name}
                    onClick={() => void setup.select(b.name)}
                    className="px-3 py-2 rounded-md text-sm font-medium"
                    style={{
                      border: setup.name === b.name ? '2px solid var(--accent)' : '1px solid var(--border)',
                      color: 'var(--text-primary)',
                      backgroundColor: 'var(--bg-primary)',
                    }}
                  >
                    {b.display_name}
                  </button>
                ))}
              </div>
            </div>
          ))}

          {setup.backend && (
            <div className="space-y-3">
              {!setup.backend.is_local && (
                <p
                  className="p-3 rounded-lg text-xs"
                  style={{ border: '1px solid var(--warning, var(--accent))', color: 'var(--text-secondary)' }}
                >
                  {t('translation_step.cloud_warning')}
                </p>
              )}
              {required.map((f) => <BackendField key={`${setup.name}-${f.key}`} field={f} setup={setup} />)}
              {optional.length > 0 && (
                <details>
                  <summary className="text-xs cursor-pointer" style={{ color: 'var(--text-muted)' }}>
                    {t('translation_step.advanced')}
                  </summary>
                  <div className="space-y-3 pt-3">
                    {optional.map((f) => <BackendField key={`${setup.name}-${f.key}`} field={f} setup={setup} />)}
                  </div>
                </details>
              )}
              <button
                type="button"
                onClick={() => void runTest()}
                disabled={testing || !setup.complete}
                className="flex items-center gap-2 px-3 py-2 rounded-md text-sm font-medium disabled:opacity-50"
                style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)', backgroundColor: 'var(--bg-primary)' }}
              >
                {testing ? <Loader2 size={14} className="animate-spin" /> : <Cpu size={14} />}
                {t('translation_step.test_connection')}
              </button>
            </div>
          )}
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            {t('translation_step.languages_hint', { source, target })}
          </p>
        </>
      )}
    </div>
  )
}
