import { useTranslation } from 'react-i18next'
import type { ActionCategory } from '@/lib/actionCategories'

interface Props {
  category: ActionCategory
  /** Text of the pill; defaults to the name of the category. */
  label?: string
}

/** A pill in the colour of one kind of action. The text always names it, colour only helps. */
export function CategoryPill({ category, label }: Props) {
  const { t } = useTranslation('common')
  return (
    <span
      data-category={category}
      className="inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium"
      style={{
        color: `var(--cat-${category})`,
        background: `color-mix(in srgb, var(--cat-${category}) 14%, transparent)`,
      }}
    >
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: `var(--cat-${category})` }} />
      {label ?? t(`categories.${category}`)}
    </span>
  )
}
