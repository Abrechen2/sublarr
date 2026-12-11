/** A Toggle that asks through the danger dialog before it switches a destructive setting on. */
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
  return (
    <>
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
