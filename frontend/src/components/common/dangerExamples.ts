/**
 * Real before/after examples for the danger dialog, built from the read-only previews the
 * repair panels already use. Pure mappers (used with a preview at hand) plus loaders (used
 * where the dialog has to fetch its own data, e.g. from a settings toggle).
 */
import type { TFunction } from 'i18next'
import { previewAudioCleanup, type AudioVideo } from '@/api/system/audioCleanup'
import { previewSweep, type SweepVideo } from '@/api/system/streamSweep'
import { getSignCues } from '@/api/system/repair'
import { api } from '@/api/core'
import type { DangerExample } from './DangerConfirmDialog'

export const MAX_EXAMPLES = 3

function baseName(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path
}

function langList(langs: string[], none: string): string {
  return langs.length > 0 ? langs.join(', ') : none
}

export function audioExamples(videos: AudioVideo[], t: TFunction): DangerExample[] {
  const none = t('danger.example.none')
  return videos
    .filter((v) => v.tracks.some((tr) => tr.action === 'remove'))
    .slice(0, MAX_EXAMPLES)
    .map((v) => {
      const removed = v.tracks.filter((tr) => tr.action === 'remove').map((tr) => tr.language || '?')
      const kept = v.tracks.filter((tr) => tr.action === 'keep').map((tr) => tr.language || '?')
      return {
        label: baseName(v.video),
        before: t('danger.example.audio_tracks', { count: v.tracks.length, langs: langList(v.tracks.map((tr) => tr.language || '?'), none) }),
        after: t('danger.example.audio_after', {
          count: kept.length,
          langs: langList(kept, none),
          removed: removed.join(', '),
        }),
      }
    })
}

export function sweepExamples(videos: SweepVideo[], t: TFunction): DangerExample[] {
  const none = t('danger.example.none')
  return videos
    .filter((v) => v.tracks.some((tr) => tr.action === 'remove' || tr.action === 'extract_remove'))
    .slice(0, MAX_EXAMPLES)
    .map((v) => {
      // A track leaves the container on remove / extract_remove; extract keeps it inside.
      const left = v.tracks.filter((tr) => tr.action !== 'remove' && tr.action !== 'extract_remove')
      return {
        label: baseName(v.video),
        before: t('danger.example.sub_tracks', { count: v.tracks.length, langs: langList(v.tracks.map((tr) => tr.language || '?'), none) }),
        after: t('danger.example.sub_tracks', { count: left.length, langs: langList(left.map((tr) => tr.language || '?'), none) }),
      }
    })
}

export async function loadAudioExamples(t: TFunction): Promise<DangerExample[]> {
  const page = await previewAudioCleanup({ scope: 'all' }, 0)
  return audioExamples(page.videos, t)
}

export async function loadSweepExamples(t: TFunction): Promise<DangerExample[]> {
  const page = await previewSweep({ scope: 'all' }, 0)
  return sweepExamples(page.videos, t)
}

/** Confirmed sign cues first (the fansub's own ASS typesets them as signs), strong ones after. */
export async function loadSignCueExamples(t: TFunction): Promise<DangerExample[]> {
  const scan = await getSignCues()
  const cues = scan.findings.flatMap((f) =>
    f.signs
      .filter((s) => s.confirmed || s.confidence === 'strong')
      .map((s) => ({ file: f.sidecar, cue: s })),
  )
  cues.sort((a, b) => Number(b.cue.confirmed) - Number(a.cue.confirmed))
  return cues.slice(0, MAX_EXAMPLES).map(({ file, cue }) => ({
    label: baseName(file),
    before: cue.under
      ? t('danger.example.cue_with_speech', { text: cue.text, speech: cue.under })
      : t('danger.example.cue', { text: cue.text }),
    after: t('danger.example.cue_removed'),
  }))
}

interface AutomationExamples {
  examples: { label: string; before: string; after: string }[]
  scanned: number
}

/**
 * Examples for the automations without a repair preview: the server runs the real processing
 * function in dry mode on the user's own sidecars (GET /automation/examples, writes nothing).
 * An empty answer shows the dialog's explanation text.
 */
export function loadAutomationExamples(kind: string) {
  return async (): Promise<DangerExample[]> => {
    const { data } = await api.get<AutomationExamples>('/automation/examples', {
      params: { kind, limit: MAX_EXAMPLES },
    })
    return data.examples.slice(0, MAX_EXAMPLES)
  }
}
