import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ExplainerButton } from '../ExplainerButton'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string, d?: string) => d ?? k }) }))

const PANEL_HEIGHT = 300
const PANEL_WIDTH = 560

function place(triggerTop: number, triggerLeft = 0) {
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
    top: triggerTop,
    bottom: triggerTop + 20,
    left: triggerLeft,
    right: triggerLeft,
    width: 0,
    height: 20,
    x: triggerLeft,
    y: triggerTop,
    toJSON: () => ({}),
  })
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(PANEL_HEIGHT)
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(PANEL_WIDTH)
}

describe('ExplainerButton placement', () => {
  afterEach(() => vi.restoreAllMocks())

  it('opens below when there is room', () => {
    place(100)
    render(<ExplainerButton topic="sweep_remove" />)
    fireEvent.click(screen.getByTestId('explainer-button-sweep_remove'))
    expect(screen.getByTestId('explainer-panel-sweep_remove').className).toContain('top-full')
  })

  it('opens upwards at the end of the page, where the status bar would cover it', () => {
    place(window.innerHeight - 40)
    render(<ExplainerButton topic="sweep_remove" />)
    fireEvent.click(screen.getByTestId('explainer-button-sweep_remove'))
    expect(screen.getByTestId('explainer-panel-sweep_remove').className).toContain('bottom-full')
  })

  it('opens towards the left when the button is near the right edge', () => {
    place(100, window.innerWidth - 100)
    render(<ExplainerButton topic="sweep_remove" />)
    fireEvent.click(screen.getByTestId('explainer-button-sweep_remove'))
    expect(screen.getByTestId('explainer-panel-sweep_remove').className).toContain('right-0')
  })
})
