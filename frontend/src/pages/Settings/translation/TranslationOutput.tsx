import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/components/shared/Toast'
import { useConfig, useUpdateConfig } from '@/hooks/useApi'
import { boolVal, strVal } from '@/lib/configUtils'
import { settingsInputStyle } from '@/styles/settingsShared'

function readOutput(config: unknown) {
  return {
    format: strVal(config, 'translation_output_format', 'auto'),
    keep: boolVal(config, 'translation_ass_keep_styles', true),
    font: strVal(config, 'translation_ass_font', 'Arial'),
    size: strVal(config, 'translation_ass_size', '20'),
    color: strVal(config, 'translation_ass_color', '#ffffff'),
    outlineColor: strVal(config, 'translation_ass_outline_color', '#000000'),
    shadowColor: strVal(config, 'translation_ass_shadow_color', '#000000'),
    margin: strVal(config, 'translation_ass_margin', '10'),
    outline: strVal(config, 'translation_ass_outline', '2'),
    shadow: strVal(config, 'translation_ass_shadow', '2'),
  }
}

export function TranslationOutput() {
  const { t } = useTranslation('settings')
  const { data } = useConfig()
  const update = useUpdateConfig()
  const [draft, setDraft] = useState<ReturnType<typeof readOutput>>()
  const values = draft ?? readOutput(data)
  const { format, keep, font, size, color, outline, shadow } = values
  const inputStyle = { ...settingsInputStyle, width: '100%', minWidth: 0 }
  return (
    <form className="grid gap-3 text-sm" onSubmit={event => {
      event.preventDefault()
      update.mutate({
        translation_output_format: format,
        ...(format === 'srt' ? {} : {
          translation_ass_keep_styles: keep,
          translation_ass_font: font.trim(),
          translation_ass_size: Number(size),
          translation_ass_color: color,
          translation_ass_outline_color: values.outlineColor,
          translation_ass_shadow_color: values.shadowColor,
          translation_ass_margin: Number(values.margin),
          translation_ass_outline: Number(outline),
          translation_ass_shadow: Number(shadow),
        }),
      }, {
        onSuccess: () => { setDraft(undefined); toast(t('translation_output.saved'), 'success') },
        onError: () => toast(t('translation_output.failed'), 'error'),
      })
    }}>
      <fieldset disabled={!data || update.isPending} className="grid gap-3 min-w-0">
        <label className="grid gap-1">{t('translation_output.format')}
          <select style={inputStyle} value={format} onChange={event => setDraft({ ...values, format: event.target.value })}>
            <option value="auto">{t('translation_output.auto')}</option>
            <option value="srt">SRT</option>
            <option value="ass">ASS</option>
          </select>
        </label>
        {format === 'srt' ? (
          <p role="status" style={{ color: 'var(--warning)' }}>{t('translation_output.warning')}</p>
        ) : (
          <>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={keep} onChange={event => setDraft({ ...values, keep: event.target.checked })} />
              {t('translation_output.keep')}
            </label>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>{t('translation_output.hint')}</p>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <label className="grid gap-1 col-span-2">{t('translation_output.font')}
                <input style={inputStyle} required maxLength={80} pattern="[^,\s][^,]*" title={t('translation_output.invalid')}
                  value={font} onChange={event => setDraft({ ...values, font: event.target.value })} />
              </label>
              <label className="grid gap-1">{t('translation_output.margin')}
                <input style={inputStyle} type="number" required min={0} max={9999} value={values.margin}
                  onChange={event => setDraft({ ...values, margin: event.target.value })} />
              </label>
              {(['color', 'outlineColor', 'shadowColor'] as const).map(key => (
                <label key={key} className="grid gap-1">{t(`translation_output.${key}`)}
                  <input type="color" className="w-full h-9" value={values[key]}
                    onChange={event => setDraft({ ...values, [key]: event.target.value })} />
                </label>
              ))}
              {(['size', 'outline', 'shadow'] as const).map(key => (
                <label key={key} className="grid gap-1">{t(`translation_output.${key}`)}
                  <input style={inputStyle} type="number" required min={key === 'size' ? 6 : 0}
                    max={key === 'size' ? 200 : 20} step={key === 'size' ? 1 : 0.1} value={values[key]}
                    onChange={event => setDraft({ ...values, [key]: event.target.value })} />
                </label>
              ))}
            </div>
            <figure className="rounded-md text-center overflow-hidden p-3" style={{ background: 'linear-gradient(120deg,#334155,#64748b)' }}>
              <figcaption className="text-xs text-white">{t('translation_output.preview')}</figcaption>
              <div className="py-2 break-words" style={{
                fontFamily: font, fontSize: Math.min(64, Number(size)), color,
                WebkitTextStroke: `${Number(outline) * 2}px ${values.outlineColor}`, paintOrder: 'stroke fill',
                paddingBottom: Math.min(60, Number(values.margin)),
                textShadow: Number(shadow) === 0 ? 'none' : `${shadow}px ${shadow}px ${values.shadowColor}`,
              }}>{t('translation_output.example')}</div>
            </figure>
          </>
        )}
        <button type="submit" className="justify-self-start rounded-md px-4 py-2 disabled:opacity-50"
          disabled={!draft} style={{ background: 'var(--accent)', color: 'var(--bg-primary)' }}>{t('translation_output.save')}</button>
      </fieldset>
    </form>
  )
}
