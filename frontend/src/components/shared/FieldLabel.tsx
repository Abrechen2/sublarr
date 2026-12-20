import { Children, cloneElement, createContext, isValidElement, type ReactNode } from 'react'

export const FieldName = createContext<string | undefined>(undefined)

/** Use the row label for a single unnamed form field. Explicit labels always win. */
export function FieldLabel({ value, children }: { value: ReactNode; children: ReactNode }) {
  const name = typeof value === 'string' ? value : undefined
  return <FieldName.Provider value={name}>
    {Children.map(children, child => {
      if (!name || !isValidElement<Record<string, unknown>>(child)
        || !['select', 'input', 'textarea'].includes(String(child.type))
        || child.props['aria-label'] || child.props['aria-labelledby']) return child
      return cloneElement(child, { 'aria-label': name })
    })}
  </FieldName.Provider>
}
