import { cloneElement, isValidElement, type ReactNode } from 'react'
import { FieldContext } from './useFieldLabel'

interface Props {
  labelId: string
  htmlFor?: string
  children: ReactNode
}

/** Connect the primary field to the visible label. Composite fields opt in via context. */
export function FieldLabel({ labelId, htmlFor, children }: Props) {
  const field = { id: htmlFor, 'aria-labelledby': labelId }
  if (
    isValidElement<Record<string, unknown>>(children) &&
    typeof children.type === 'string' &&
    ['select', 'input', 'textarea'].includes(children.type)
  ) {
    const props = children.props
    return cloneElement(children, {
      id: props.id ?? htmlFor,
      ...(!props['aria-label'] && !props['aria-labelledby'] && { 'aria-labelledby': labelId }),
    })
  }
  return <FieldContext.Provider value={field}>{children}</FieldContext.Provider>
}
