import { useLibrary } from '@/hooks/useLibraryApi';
import { api } from '@/api/core';
import { encodings, decodeFile, spokenLanguage } from './language';
import { useState, useRef, useEffect, useEffectEvent, useMemo, lazy, Suspense } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { Link, useLocation } from 'react-router-dom';
import {
  Clapperboard,
  FilePlus2,
  Film,
  FolderOpen,
  Search,
  Subtitles,
  ChevronRight,
  Settings,
  BookOpen,
} from 'lucide-react';
import { useConfig } from '@/hooks/useApi';
import {
  getSeriesDetail,
  listEpisodeSubtitles,
  listMovieSubtitles,
  listEpisodeTracks,
} from '@/api/library';
import { getSubtitleContent } from '@/api/system/tools';
import { fetchEmbeddedSubtitle } from '@/api/settings';
import { visible, readDoc, type TrackDoc } from './document';
import { Recent } from './Recent';
import type { Snapshot } from './workspace';
import { useTitles, titleKey, type Title } from './useTitles';
import './studio.css';

export type Project = {
  seriesId?: number;
  episodeId?: number;
  instance?: string | null;
  startIndex?: number;
  timing?: boolean;
  name: string;
  video?: string;
  doc: TrackDoc;
  audio: string[];
  audioLanguages?: string[];
};
const Editor = lazy(() => import('./Editor'));
export default function Studio() {
  const config = useConfig();
  const { t } = useTranslation('common');
  if (config.isLoading) return <p>{t('studio.loading')}</p>;
  if (!config.data?.studio_enabled)
    return (
      <Link className="p-6 block" to="/settings/subtitles/studio">
        {t('studio.enable')} →
      </Link>
    );
  return <Workspace />;
}
function Workspace() {
  const { t } = useTranslation('common');
  const location = useLocation();
  const target = location.state?.studio as
    import('@/components/shared/StudioLink').StudioTarget | undefined;
  const [resume, setResume] = useState<Snapshot>();
  const [project, setProject] = useState<Project>();
  const [title, setTitle] = useState<Title>();
  const [episode, setEpisode] = useState<number>();
  const [filter, setFilter] = useState('');
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState(false);
  const [encoding, chooseEncoding] = useState('utf-8');
  const input = useRef<HTMLInputElement>(null);
  const library = useLibrary();
  const [limit, setLimit] = useState(60);
  const titleList = useRef<HTMLDivElement>(null);
  const series = useQuery({
    queryKey: ['series', title && !title.movie ? title.id : null, title?.instance ?? null],
    queryFn: () => getSeriesDetail(title!.id, title!.instance),
    enabled: !!title && !title.movie && !project,
    staleTime: 30000,
  });
  const files = useQuery({
    queryKey: ['studio', 'files', title && titleKey(title), episode],
    enabled: !project && !!title && (title.movie || episode !== undefined),
    queryFn: async () => {
      const instance = title!.instance;
      const [result, tracks] = await Promise.all([
        title!.movie
          ? listMovieSubtitles(title!.id, instance)
          : listEpisodeSubtitles(episode!, instance),
        title!.movie ? null : listEpisodeTracks(episode!, instance).catch(() => null),
      ]);
      return { ...result, tracks: tracks?.tracks ?? [] };
    },
  });
  const tracks = files.data?.tracks ?? [];
  const video = files.data?.video_path;
  const exportsQuery = useQuery({
    queryKey: ['studio', 'exports', video],
    enabled: !!video && !project,
    staleTime: 0,
    retry: false,
    queryFn: async () =>
      (
        await api.post<{ path: string; language: string; format: string; modifier?: string }[]>(
          '/studio/exports',
          { path: video, start_ms: 0 }
        )
      ).data,
  });
  const audioTracks = tracks.filter(x => x.codec_type === 'audio');
  const audio = audioTracks.map((x, i) =>
    [i + 1, x.language, x.title, x.codec].filter(Boolean).join(' · ')
  );
  // Keep the first visible collection in place when the slower one arrives.
  const [moviesFirst, setMoviesFirst] = useState(false);
  useEffect(() => {
    if (library.isLoading && library.data.movies.length && !library.data.series.length)
      setMoviesFirst(true);
  }, [library.isLoading, library.data]);
  const titles = useTitles(library.data, filter, moviesFirst);
  const [episodeLimit, showEpisodes] = useState(60);
  const episodes = useMemo(
    () => series.data?.episodes.filter(x => x.has_file) ?? [],
    [series.data]
  );
  // Grow on scroll or keyboard focus. Keep focused rows mounted.
  const revealMore = () => setLimit(Math.min(limit + 60, titles.length));
  const selected = series.data?.episodes.find(x => x.id === episode);
  useEffect(() => {
    setError(false);
  }, [title, episode]);
  async function open(name: string, read?: () => Promise<string>) {
    setError(false);
    setOpening(true);
    try {
      const doc = read
        ? readDoc(await read())
        : { newline: '\n', cues: [{ start: 0, end: 2500, text: '' }] };
      setProject({
        name,
        doc,
        video,
        audio,
        audioLanguages: audioTracks.map(x => spokenLanguage(x.language)),
        episodeId: video && title && !title.movie ? episode : undefined,
        instance: title?.instance,
        seriesId: video && title && !title.movie ? title.id : undefined,
      });
    } catch {
      setError(true);
    } finally {
      setOpening(false);
    }
  }
  const confirmMismatch = useEffectEvent(() => confirm(t('studio.mismatch')));
  useEffect(() => {
    if (!target?.path) return;
    const controller = new AbortController();
    const path = target.path;
    setOpening(true);
    getSubtitleContent(path, controller.signal)
      .then(({ content }) => {
        if (controller.signal.aborted) return;
        const doc = readDoc(content);
        let startIndex = 0;
        if (target.at !== undefined) {
          const normalize = (s: string) => visible(s).replace(/\\s+/g, ' ').trim();
          const matches = doc.cues.flatMap((c, i) =>
            Math.abs(c.start - target.at!) <= 30 &&
            (!target.text || normalize(c.text) === normalize(target.text))
              ? [i]
              : []
          );
          if (matches.length !== 1) {
            if (!confirmMismatch()) return;
            startIndex = doc.cues.reduce(
              (best, c, i) =>
                Math.abs(c.start - target.at!) < Math.abs(doc.cues[best].start - target.at!)
                  ? i
                  : best,
              0
            );
          } else startIndex = matches[0];
          doc.cues[startIndex].review = true;
        }
        setProject({
          doc,
          name: path.split('/').pop()!,
          audio: [],
          video: target.video,
          timing: target.timing,
          startIndex,
        });
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      })
      .finally(() => {
        if (!controller.signal.aborted) setOpening(false);
      });
    return () => {
      controller.abort();
    };
  }, [target]);
  if (project)
    return (
      <Suspense fallback={<p role="status">{t('studio.loading')}</p>}>
        <Editor
          project={project}
          resume={resume}
          close={() => {
            setProject(undefined);
            setResume(undefined);
          }}
        />
      </Suspense>
    );
  const entries =
    files.data?.subtitles.filter(x => ['ass', 'srt'].includes(x.format.toLowerCase())) ?? [];
  const savedFiles = exportsQuery.data?.filter(f => !entries.some(e => e.path === f.path)) ?? [];
  const embedded = tracks.filter(
    x =>
      x.codec_type === 'subtitle' &&
      ['ass', 'subrip', 'srt', 'mov_text'].includes(x.codec.toLowerCase())
  );
  return (
    <div className="studio">
      <aside>
        <h2>
          <Clapperboard />
          {t('studio.title')}
        </h2>
        <button
          className="selected"
          onClick={() => {
            setTitle(undefined);
            setEpisode(undefined);
            setFilter('');
          }}
        >
          <BookOpen />
          {t('studio.library')}
        </button>
        <button disabled={opening} onClick={() => input.current?.click()}>
          <FolderOpen />
          {t('studio.local')}
        </button>
        <details>
          <summary>{t('studio.encoding')}</summary>
          <label>
            {t('studio.encoding')}
            <select value={encoding} onChange={e => chooseEncoding(e.target.value)}>
              {encodings.map(e => (
                <option key={e} value={e}>
                  {e.toUpperCase()}
                </option>
              ))}
            </select>
          </label>
        </details>
        <input
          hidden
          ref={input}
          type="file"
          accept=".ass,.srt"
          onChange={e => {
            const f = e.target.files?.[0];
            e.target.value = '';
            if (!f) return;
            if (f.size > 5000000) {
              setError(true);
              return;
            }
            void open(f.name, async () => decodeFile(await f.arrayBuffer(), encoding));
          }}
        />
        <button
          disabled={opening}
          onClick={() =>
            open(
              video
                ?.split('/')
                .pop()
                ?.replace(/\.[^.]+$/, '') || t('studio.untitled')
            )
          }
        >
          <FilePlus2 />
          {t('studio.new')}
        </button>
        <Link to="/settings/subtitles/studio">
          <Settings />
          {t('studio.settings')}
        </Link>
      </aside>
      <section>
        <div className="st-head">
          <div>
            <small>{t('studio.title')}</small>
            <h1>{t('studio.select')}</h1>
          </div>
          <span className="st-pill">{t('studio.safe')}</span>
        </div>
        <p className="st-hint">{t('studio.intro')}</p>
        {error && <p role="alert">{t('studio.readError')}</p>}
        {opening && <p role="status">{t('studio.loading')}</p>}
        <Recent
          open={s => {
            setResume(s);
            setProject(s.project);
          }}
        />
        <fieldset className="st-columns" disabled={opening}>
          <div className="st-box">
            <h2>
              <BookOpen />
              {t('studio.library')}
            </h2>
            <label className="st-search">
              <Search />
              <input
                placeholder={t('studio.search')}
                aria-label={t('studio.search')}
                value={filter}
                onChange={e => {
                  setFilter(e.target.value);
                  setLimit(60);
                  if (titleList.current) titleList.current.scrollTop = 0;
                }}
              />
            </label>
            <div
              className="st-scroll"
              ref={titleList}
              onScroll={e => {
                const el = e.currentTarget;
                if (
                  limit < titles.length &&
                  el.scrollTop + el.clientHeight >= el.scrollHeight - 300
                )
                  revealMore();
              }}
            >
              {library.isError && <p role="alert">{t('studio.failed')}</p>}
              {titles.slice(0, limit).map((x, index) => (
                <button
                  key={titleKey(x)}
                  onFocus={index === limit - 1 && limit < titles.length ? revealMore : undefined}
                  className={title && titleKey(title) === titleKey(x) ? 'selected' : ''}
                  onClick={() => {
                    if (!title || titleKey(title) !== titleKey(x)) showEpisodes(60);
                    setTitle(x);
                    setEpisode(undefined);
                  }}
                >
                  {x.movie ? <Film /> : <Clapperboard />}
                  <span>{x.title}</span>
                  <ChevronRight />
                </button>
              ))}
              {library.isLoading && <p role="status">{t('studio.loading')}</p>}
              {!library.isLoading && !library.isError && titles.length === 0 && t('studio.none')}
            </div>
          </div>
          <div className="st-box">
            <h2>
              <Film />
              {title?.title || t('studio.episodes')}
            </h2>
            {!title ? (
              <p className="st-hint">{t('studio.pickTitle')}</p>
            ) : title.movie ? (
              <p>{t('studio.movie')}</p>
            ) : series.isPending ? (
              t('studio.loading')
            ) : series.isError ? (
              t('studio.failed')
            ) : (
              <div
                className="st-scroll"
                key={titleKey(title)}
                onScroll={e => {
                  const el = e.currentTarget;
                  if (
                    episodeLimit < episodes.length &&
                    el.scrollTop + el.clientHeight >= el.scrollHeight - 300
                  )
                    showEpisodes(episodeLimit + 60);
                }}
              >
                {episodes.slice(0, episodeLimit).map(x => (
                  <button
                    key={x.id}
                    className={episode === x.id ? 'selected' : ''}
                    onClick={() => setEpisode(x.id)}
                  >
                    <b>
                      S{String(x.season).padStart(2, '0')}E{String(x.episode).padStart(2, '0')}
                    </b>
                    <span>{x.title}</span>
                    <ChevronRight />
                  </button>
                ))}
                {episodeLimit < episodes.length && (
                  <button onClick={() => showEpisodes(episodeLimit + 60)}>
                    {t('studio.moreAnalysis')}
                  </button>
                )}
                {!episodes.length && t('studio.none')}
              </div>
            )}
          </div>
          <div className="st-box">
            <h2>
              <Subtitles />
              {t('studio.tracks')}
            </h2>
            {!title || (!title.movie && !selected) ? (
              <p className="st-hint">{t('studio.pickEpisode')}</p>
            ) : files.isPending ? (
              t('studio.loading')
            ) : files.isError ? (
              t('studio.failed')
            ) : (
              <>
                <p className="st-hint">{selected?.title || title.title}</p>
                {savedFiles.map(x => (
                  <button
                    key={x.path}
                    title={x.path.split('/').pop()}
                    onClick={() =>
                      open(
                        x.path.split('/').pop()!,
                        async () => (await getSubtitleContent(x.path)).content
                      )
                    }
                  >
                    <b>Studio · {x.format.toUpperCase()}</b>
                    <span>
                      {x.language} {x.modifier}
                    </span>
                    <ChevronRight />
                  </button>
                ))}
                {entries.map(x => (
                  <button
                    key={x.path}
                    title={x.path.split('/').pop()}
                    onClick={() =>
                      open(
                        x.path.split('/').pop()!,
                        async () => (await getSubtitleContent(x.path)).content
                      )
                    }
                  >
                    <b>{x.format.toUpperCase()}</b>
                    <span>
                      {x.language} {x.modifier}
                    </span>
                    <ChevronRight />
                  </button>
                ))}
                {embedded.map(x => (
                  <button
                    key={x.sub_index}
                    onClick={() =>
                      open((video?.split('/').pop() || title.title) + '.' + x.language, () =>
                        fetchEmbeddedSubtitle(video!, x.sub_index)
                      )
                    }
                  >
                    <b>{x.codec}</b>
                    <span>
                      {x.language} · {x.title || t('studio.embedded')}
                    </span>
                    <ChevronRight />
                  </button>
                ))}
                {!savedFiles.length && !entries.length && !embedded.length && (
                  <p>{t('studio.empty')}</p>
                )}
                <button
                  className="primary"
                  onClick={() =>
                    open(
                      video
                        ?.split('/')
                        .pop()
                        ?.replace(/\.[^.]+$/, '') || title.title
                    )
                  }
                >
                  <FilePlus2 />
                  {t('studio.new')}
                </button>
              </>
            )}
          </div>
        </fieldset>
      </section>
    </div>
  );
}
