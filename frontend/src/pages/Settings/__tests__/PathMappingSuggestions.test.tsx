import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

const getSuggestions = vi.fn()
vi.mock('@/api/pathMapping', () => ({ getPathMappingSuggestions: () => getSuggestions() }))

import { PathMappingSuggestions, applySuggestion } from '../PathMappingSuggestions'

const suggestion = (over = {}) => ({
  kind: 'series',
  mapping: '/tv=/data/tv',
  remote: '/tv',
  local: '/data/tv',
  evidence: {
    source: 'sonarr:main',
    arr_path: '/tv/Show',
    media_server: 'Jellyfin',
    media_server_path: '/data/tv/Show',
    matched_folders: 3,
    local_exists: true,
    ...over,
  },
})

describe('applySuggestion', () => {
  it('appends to an existing value and never duplicates a remote prefix', () => {
    expect(applySuggestion('', '/tv=/d')).toBe('/tv=/d')
    expect(applySuggestion('/a=/b', '/tv=/d')).toBe('/a=/b;/tv=/d')
    expect(applySuggestion('/tv=/old', '/tv=/d')).toBe('/tv=/old')
  })
})

describe('PathMappingSuggestions', () => {
  beforeEach(() => vi.clearAllMocks())

  it('lists suggestions with both paths and Apply only calls onChange', async () => {
    getSuggestions.mockResolvedValue({ suggestions: [suggestion()], reason: null, errors: [] })
    const onChange = vi.fn()
    render(<PathMappingSuggestions value="/a=/b" onChange={onChange} />)
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByTestId('path-mapping-suggest-button'))
    const card = await screen.findByTestId('path-mapping-suggestion')
    expect(card.textContent).toContain('/tv/Show')
    expect(card.textContent).toContain('/data/tv/Show')
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByTestId('path-mapping-suggestion-apply'))
    expect(onChange).toHaveBeenCalledWith('/a=/b;/tv=/data/tv')
  })

  it('warns when the media server path is not visible to Sublarr', async () => {
    getSuggestions.mockResolvedValue({
      suggestions: [suggestion({ local_exists: false })],
      reason: null,
      errors: [],
    })
    render(<PathMappingSuggestions value="" onChange={vi.fn()} />)
    fireEvent.click(screen.getByTestId('path-mapping-suggest-button'))
    expect(await screen.findByTestId('path-mapping-suggestion-unverified')).toBeInTheDocument()
  })

  it('degrades to a manual-entry message when nothing is found', async () => {
    getSuggestions.mockResolvedValue({ suggestions: [], reason: 'no_media_server', errors: [] })
    render(<PathMappingSuggestions value="" onChange={vi.fn()} />)
    fireEvent.click(screen.getByTestId('path-mapping-suggest-button'))
    expect((await screen.findByTestId('path-mapping-suggest-empty')).textContent).toBe(
      'path_mapping.suggest.reason_no_media_server',
    )
  })

  it('shows an error when the request fails', async () => {
    getSuggestions.mockRejectedValue(new Error('x'))
    render(<PathMappingSuggestions value="" onChange={vi.fn()} />)
    fireEvent.click(screen.getByTestId('path-mapping-suggest-button'))
    await waitFor(() => expect(screen.getByTestId('path-mapping-suggest-error')).toBeInTheDocument())
  })
})
