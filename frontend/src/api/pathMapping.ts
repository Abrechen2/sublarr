import { api } from '@/api/core'

export interface PathMappingSuggestion {
  kind: 'series' | 'movie'
  mapping: string
  remote: string
  local: string
  evidence: {
    source: string
    arr_path: string
    media_server: string
    media_server_path: string
    matched_folders: number
    local_exists: boolean
  }
}

export interface PathMappingSuggestions {
  suggestions: PathMappingSuggestion[]
  reason: string | null
  errors: { source: string; error: string }[]
}

export async function getPathMappingSuggestions(): Promise<PathMappingSuggestions> {
  const { data } = await api.get('/path-mapping/suggest')
  return data
}
