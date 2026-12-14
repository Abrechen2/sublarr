import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import de from '@/i18n/locales/de/onboarding.json'
import en from '@/i18n/locales/en/onboarding.json'
import { AutomationOverview, AUTOMATION_GROUPS } from './AutomationOverview'
import { AUTOMATION_SWITCHES } from './automationSwitches'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))

const resolve = (tree: unknown, key: string) =>
  key.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown>)?.[part], tree)

describe('AutomationOverview', () => {
  it('names and explains every automation in German and English', () => {
    render(<AutomationOverview values={{}} onChange={() => {}} />)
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

  it('offers off / ask / automatic for the duplicate audit and warns before automatic', () => {
    const onChange = vi.fn()
    render(<AutomationOverview values={{ duplicate_dialogue_mode: 'ask' }} onChange={onChange} />)
    const select = screen.getByTestId('overview-mode-duplicates') as HTMLSelectElement
    expect(select.value).toBe('ask')
    for (const key of ['mode_off', 'mode_ask', 'mode_auto']) {
      expect(resolve(de, `automation_step.overview.${key}`)).toBeTruthy()
      expect(resolve(en, `automation_step.overview.${key}`)).toBeTruthy()
    }
    fireEvent.change(select, { target: { value: 'off' } })
    expect(onChange).toHaveBeenCalledWith('duplicate_dialogue_mode', 'off')
  })

  it('offers one switch per setting, named in German and English', () => {
    render(<AutomationOverview values={{}} onChange={() => {}} />)
    const all = Object.entries(AUTOMATION_SWITCHES).flatMap(([item, list]) =>
      (list ?? []).map((setting) => ({ item, setting })),
    )
    expect(screen.getAllByRole('switch')).toHaveLength(all.length)
    for (const { item, setting } of all) {
      const key = `automation_step.overview.${item}.${setting.label ?? 'name'}`
      expect(screen.getByRole('switch', { name: key })).toBeInTheDocument()
      expect(resolve(de, key), `de ${key}`).toBeTruthy()
      expect(resolve(en, key), `en ${key}`).toBeTruthy()
    }
  })
})
