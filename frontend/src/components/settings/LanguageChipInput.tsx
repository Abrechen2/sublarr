/** Language codes as removable chips; a comma or Enter commits the typed code. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useFieldLabel } from '@/components/shared/useFieldLabel'
import { X } from 'lucide-react'

interface LanguageChipInputProps {
  value: string[]
  onChange: (codes: string[]) => void
}

export function LanguageChipInput({ value, onChange }: LanguageChipInputProps) {
  const { t } = useTranslation('settings')
  const field = useFieldLabel()
  const [draft, setDraft] = useState('')

  const commit = (raw: string) => {
    const codes = raw
      .split(',')
      .map((c) => c.trim().toLowerCase())
      .filter((c) => c !== '' && !value.includes(c))
    setDraft('')
    if (codes.length > 0) onChange([...value, ...new Set(codes)])
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {value.map((code) => (
        <span
          key={code}
          className="inline-flex items-center gap-1 rounded border border-border bg-page px-2 py-0.5 text-xs text-foreground"
        >
          {code}
          <button
            type="button"
            aria-label={t('subtitle_automation_page.cleanup.audio_keep_remove', 'Remove: {{code}}', { code })}
            onClick={() => onChange(value.filter((c) => c !== code))}
            className="text-muted hover:text-foreground"
          >
            <X size={11} />
          </button>
        </span>
      ))}
      <input
        {...field}
        value={draft}
        onChange={(e) => {
          const next = e.target.value
          if (next.includes(',')) commit(next)
          else setDraft(next)
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault()
            commit(draft)
          }
        }}
        onBlur={() => commit(draft)}
        placeholder={t('subtitle_automation_page.cleanup.audio_keep_placeholder', 'Type a language code, comma or Enter')}
        className="w-48 rounded border border-border bg-page px-2 py-0.5 text-xs"
      />
    </div>
  )
}
