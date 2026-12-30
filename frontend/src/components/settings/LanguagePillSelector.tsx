import { useFieldLabel } from '@/components/shared/useFieldLabel'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

interface LanguageOption {
  readonly value: string
  readonly label: string
}

interface Props {
  readonly id?: string
  readonly value: string[]
  readonly options: readonly LanguageOption[]
  readonly onChange: (newValue: string[]) => void
  readonly placeholder?: string
}

export function LanguagePillSelector({
  id,
  value,
  options,
  onChange,
  placeholder,
}: Props) {
  const { t: tc } = useTranslation('common')
  const field = useFieldLabel()
  const prompt = placeholder ?? tc('settings:language_profiles.add_language')
  const available = options.filter((o) => !value.includes(o.value))

  const remove = (lang: string) => onChange(value.filter((v) => v !== lang))

  const add = (lang: string) => {
    if (lang && !value.includes(lang)) onChange([...value, lang])
  }

  return (
    <div className="flex flex-col gap-2">
      <div
        className="flex flex-wrap gap-1.5 min-h-9 py-1.5 px-2 bg-page border border-border rounded-md items-center"
      >
        {value.map((lang) => {
          const opt = options.find((o) => o.value === lang)
          return (
            <span
              key={lang}
              className="inline-flex items-center gap-1 bg-accent-bg border border-accent-dim rounded px-2 py-0.5 text-xs text-accent"
            >
              {opt?.label ?? lang}
              <button
                type="button"
                aria-label={`${tc('ui.remove')} · ${opt?.label ?? lang}`}
                onClick={() => remove(lang)}
                className="inline-flex items-center bg-transparent border-none text-muted cursor-pointer p-0 ml-0.5"
              >
                <X size={11} />
              </button>
            </span>
          )
        })}
        {value.length === 0 && (
          <span className="text-xs text-muted">—</span>
        )}
      </div>

      {available.length > 0 && (
        <select
          {...field}
          id={id ?? field.id}
          aria-label={id || field['aria-labelledby'] ? undefined : prompt}
          value=""
          onChange={(e) => {
            add(e.target.value)
            e.target.value = ''
          }}
          className="w-[220px] bg-elevated text-foreground border border-border rounded-md px-3 py-[7px] text-xs font-sans"
        >
          <option value="">{prompt}</option>
          {available.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      )}
    </div>
  )
}
