import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/core';
import type { Project } from './index';

export function useStudioAudio(project: Project, enabled: boolean) {
  const info = useQuery({
    queryKey: ['studio', 'info', project.video],
    enabled: !!project.video && enabled,
    staleTime: 30000,
    queryFn: async () =>
      (
        await api.post<{ duration?: number; version: string; audio_languages?: string[] }>(
          '/studio/info',
          {
            path: project.video,
            start_ms: 0,
            include_audio: true,
          }
        )
      ).data,
    retry: false,
  });
  const tags = info.data?.audio_languages;
  const audioLabels = tags?.length
    ? tags.map((tag, i) => project.audio[i] ?? [i + 1, tag].filter(Boolean).join(' · '))
    : project.audio;
  return { info, tags, audioLabels };
}
