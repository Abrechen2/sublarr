import { FieldLabel } from '@/components/shared/FieldLabel'
import { useId, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { InfoTooltip } from './InfoTooltip'
import { useAdvancedSettings } from '@/contexts/AdvancedSettingsContext'

interface SettingRowProps {
  label: string
  description?: string
  helpText?: string
  advanced?: boolean
  htmlFor?: string
  children: ReactNode
  className?: string
}

export function SettingRow({
  label,
  description,
  helpText,
  advanced,
  htmlFor,
  children,
  className = '',
}: SettingRowProps) {
  const labelId = useId()
  const { showAdvanced } = useAdvancedSettings()
  const { t } = useTranslation('settings')

  if (advanced && !showAdvanced) return null

  return (
    <div
      className={`grid grid-cols-1 md:grid-cols-[200px_1fr] gap-2 md:gap-6 items-start py-3 ${className}`}
      style={advanced ? { borderLeft: '2px solid var(--warning)', paddingLeft: '10px' } : undefined}
    >
      <div className="flex flex-col gap-0.5 pt-0.5 min-w-0">
        <div className="flex items-center gap-1.5 flex-wrap">
          {htmlFor ? (
            <label id={labelId} htmlFor={htmlFor} className="text-[13px] font-medium text-foreground">
              {label}
            </label>
          ) : (
            <span id={labelId} className="text-[13px] font-medium text-foreground">
              {label}
            </span>
          )}
          {helpText && <InfoTooltip text={helpText} />}
          {advanced && (
            <span
              className="text-[10px] px-1.5 py-0.5 rounded font-medium"
              style={{ backgroundColor: 'color-mix(in srgb, var(--warning) 12%, transparent)', color: 'var(--warning)' }}
            >
              {t('advanced_badge')}
            </span>
          )}
        </div>
        {description && (
          <span className="text-[12px] leading-relaxed text-muted">
            {description}
          </span>
        )}
      </div>
      <div className="flex items-center min-w-0 min-h-[32px]">
        <FieldLabel labelId={labelId} htmlFor={htmlFor}>{children}</FieldLabel>
      </div>
    </div>
  )
}
