import { createContext, useContext } from 'react'

interface FieldAttributes {
  id?: string
  'aria-label'?: string
  'aria-labelledby'?: string
}

export const FieldContext = createContext<FieldAttributes>({})

export function useFieldLabel(label?: string): FieldAttributes {
  const field = useContext(FieldContext)
  return label ? { id: field.id, 'aria-label': label } : field
}
