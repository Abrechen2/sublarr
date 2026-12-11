import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { NewVideosNote } from '../NewVideosNote'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

const wrap = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>)

describe('NewVideosNote', () => {
  it('links to the automation page where there is a switch for new videos', () => {
    wrap(<NewVideosNote topic="sweep_remove" newVideos="automation" risk="risky" />)
    expect(screen.getByRole('link', { name: 'repair_page.new_auto_link' })).toHaveAttribute(
      'href',
      '/settings/automation/subtitle',
    )
  })

  it('says so when a tool only runs on request', () => {
    wrap(<NewVideosNote topic="audio_cleanup" newVideos="manual" risk="safe" />)
    expect(screen.getByText('repair_page.new_manual')).toBeInTheDocument()
    expect(screen.queryByRole('link')).toBeNull()
  })

  it('marks tools that rewrite the video as risky and the rest as backed up', () => {
    wrap(<NewVideosNote topic="audio_cleanup" newVideos="manual" risk="risky" />)
    expect(screen.getByTestId('risk-risky-audio_cleanup')).toBeInTheDocument()
    wrap(<NewVideosNote topic="sign_cues" newVideos="in_card" risk="safe" />)
    expect(screen.getByTestId('risk-safe-sign_cues')).toBeInTheDocument()
  })

  it('opens a picture of what the tool does', () => {
    wrap(<NewVideosNote topic="wrong_episode" newVideos="manual" risk="safe" />)
    fireEvent.click(screen.getByTestId('explainer-button-wrong_episode'))
    expect(screen.getByTestId('explainer-panel-wrong_episode')).toBeInTheDocument()
  })
})
