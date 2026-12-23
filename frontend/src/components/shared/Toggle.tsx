import { useContext } from 'react'
import { FieldName } from './FieldLabel'

interface ToggleProps {
  checked: boolean
  onChange: (val: boolean) => void
  disabled?: boolean
  /** Accessible name, for switches without a surrounding label. */
  label?: string
}

export function Toggle({ checked, onChange, disabled = false, label }: ToggleProps) {
  const field = useContext(FieldName)
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label ?? field}
      disabled={disabled}
      onClick={() => !disabled && onChange(!checked)}
      className="relative inline-flex shrink-0 items-center rounded-full transition-all duration-200 focus-visible:outline-2 focus-visible:outline-accent focus-visible:outline-offset-2"
      style={{
        width: 40,
        height: 22,
        backgroundColor: checked ? 'var(--accent)' : 'var(--border)',
        opacity: disabled ? 0.5 : 1,
        cursor: disabled ? 'not-allowed' : 'pointer',
      }}
    >
      <span
        className="inline-block rounded-full bg-white shadow transition-transform duration-200"
        style={{
          width: 16,
          height: 16,
          transform: checked ? 'translateX(20px)' : 'translateX(3px)',
        }}
      />
    </button>
  )
}
