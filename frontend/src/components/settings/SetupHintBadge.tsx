import { useTranslation } from 'react-i18next'
import { useSetupHints } from '@/hooks/useSetupHints'

interface Props {
  testId: string
  className?: string
}

/** The small blue number on the Settings entry: open setup hints. */
export function SetupHintBadge({ testId, className = '' }: Props) {
  const { t } = useTranslation('common')
  const { count } = useSetupHints()
  if (count === 0) return null
  return (
    <span
      data-testid={testId}
      title={t('nav.setup_hints', { count })}
      className={`min-w-[14px] rounded-full bg-info px-1 text-white text-center text-[9px] font-bold leading-[14px] ${className}`}
    >
      {count > 9 ? '9+' : count}
    </span>
  )
}
