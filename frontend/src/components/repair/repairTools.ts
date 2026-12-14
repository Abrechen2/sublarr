
export type RepairGroupId = 'subtitles' | 'videos' | 'evaluation'

export interface RepairTool {
  /** The URL segment: /repair/<id>. */
  readonly id: string
  readonly group: Exclude<RepairGroupId, 'evaluation'>
  /** The tool filters by subtitle language (shown once, in the page's scope section). */
  readonly usesLanguage: boolean
  /** The tool rewrites video files (preview and backup first). */
  readonly risk: 'safe' | 'risky'
  readonly topic:
    | 'wrong_episode'
    | 'duplicate_dialogue'
    | 'sign_cues'
    | 'sweep_remove'
    | 'audio_cleanup'
    | null
  readonly newVideos: 'manual' | 'automation' | 'in_card' | null
}

export const REPAIR_TOOLS: readonly RepairTool[] = [
  { id: 'damaged', group: 'subtitles', usesLanguage: true, risk: 'safe', topic: null, newVideos: null },
  { id: 'wrong-episode', group: 'subtitles', usesLanguage: true, risk: 'safe', topic: 'wrong_episode', newVideos: 'manual' },
  { id: 'duplicate-dialogue', group: 'subtitles', usesLanguage: true, risk: 'safe', topic: 'duplicate_dialogue', newVideos: 'manual' },
  { id: 'language-agreement', group: 'subtitles', usesLanguage: true, risk: 'safe', topic: null, newVideos: null },
  { id: 'sign-cues', group: 'subtitles', usesLanguage: true, risk: 'safe', topic: 'sign_cues', newVideos: 'in_card' },
  { id: 'stream-sweep', group: 'videos', usesLanguage: false, risk: 'risky', topic: 'sweep_remove', newVideos: 'automation' },
  { id: 'audio-cleanup', group: 'videos', usesLanguage: false, risk: 'risky', topic: 'audio_cleanup', newVideos: 'manual' },
]

export const DEFAULT_TOOL = REPAIR_TOOLS[0].id

export const REPAIR_GROUPS: readonly Exclude<RepairGroupId, 'evaluation'>[] = ['subtitles', 'videos']

export function toolById(id: string | undefined): RepairTool | undefined {
  return REPAIR_TOOLS.find((tool) => tool.id === id)
}

