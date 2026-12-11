import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import de from '@/i18n/locales/de/onboarding.json'
import en from '@/i18n/locales/en/onboarding.json'
import { AutomationOverview, AUTOMATION_GROUPS } from './AutomationOverview'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))

const resolve = (tree: unknown, key: string) =>
  key.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown>)?.[part], tree)

describe('AutomationOverview', () => {
  it('names and explains every automation in German and English', () => {
    render(<AutomationOverview />)
    const keys = AUTOMATION_GROUPS.flatMap((g) => [
      `automation_step.overview.group.${g.id}`,
      ...g.items.flatMap((i) => [
        `automation_step.overview.${i}.name`,
        `automation_step.overview.${i}.text`,
      ]),
    ])
    for (const key of keys) {
      expect(screen.getByText(key)).toBeInTheDocument()
      expect(resolve(de, key), `de ${key}`).toBeTruthy()
      expect(resolve(en, key), `en ${key}`).toBeTruthy()
    }
  })

  it('offers no switches', () => {
    render(<AutomationOverview />)
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })
})
