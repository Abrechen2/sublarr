/** A Toggle that asks through the danger dialog before it switches a destructive setting on. */
import { useTranslation } from 'react-i18next'
import { TriangleAlert } from 'lucide-react'
import { Toggle } from '@/components/shared/Toggle'
import { useDangerConfirm, type DangerSettingKey } from './useDangerConfirm'

interface Props {
  settingKey: DangerSettingKey
  checked: boolean
  onChange: (value: boolean) => void
  disabled?: boolean
  label?: string
}

export function DangerToggle({ settingKey, checked, onChange, disabled, label }: Props) {
  const { confirmThen, dialog } = useDangerConfirm(settingKey)
  const { t } = useTranslation('common')
  return (
    <>
      <span
        data-testid="danger-badge"
        title={t('danger.warning')}
        className="inline-flex items-center gap-1 text-[10px] font-semibold px-1.5 py-0.5 rounded mr-2"
        style={{
          color: 'var(--warning)',
          backgroundColor: 'color-mix(in srgb, var(--warning) 14%, transparent)',
        }}
      >
        <TriangleAlert size={11} aria-hidden="true" />
        {t('danger.badge')}
      </span>
      <Toggle
        checked={checked}
        label={label}
        disabled={disabled}
        onChange={(next) => (next ? confirmThen(() => onChange(true)) : onChange(false))}
      />
      {dialog}
    </>
  )
}
