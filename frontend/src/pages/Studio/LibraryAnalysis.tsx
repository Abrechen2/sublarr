import { memo, useMemo, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useLibrary } from '@/hooks/useLibraryApi';
import { useConfig } from '@/hooks/useApi';
import { getSeriesDetail, listSeriesSubtitles, listMovieSubtitles } from '@/api/library';
import { getSubtitleContent } from '@/api/system/tools';
import type { SidecarSubtitle as File } from '@/types/library';
import { readDoc } from './document';
import { initial, findings } from './workspace';
import { analyze } from './analysis';
import { Report } from './AnalysisPanel';
import './analysis.css';

import { useTitles, titleKey, type Title } from './useTitles';
type Entry = { id: number; label: string; season: number; files: File[]; video: string };
type Result = {
  label: string;
  path?: string;
  video: string;
  report?: ReturnType<typeof analyze>;
  error?: string;
};
async function load(item: Title): Promise<Entry[]> {
  const { id, instance } = item;
  if (item.movie) {
    const r = await listMovieSubtitles(id, instance);
    return [{ id, label: item.title, season: 0, files: r.subtitles, video: r.video_path }];
  }
  const [s, r] = await Promise.all([
    getSeriesDetail(id, instance),
    listSeriesSubtitles(id, instance),
  ]);
  return s.episodes
    .filter(e => e.has_file)
    .sort((a, b) => a.season - b.season || a.episode - b.episode)
    .map(e => ({
      id: e.id,
      label: 'S' + e.season + ' E' + e.episode + ' · ' + e.title,
      video: e.file_path,
      season: e.season,
      files: r.subtitles[String(e.id)] ?? [],
    }));
}
async function read(f: File, signal: AbortSignal) {
  if (f.size_bytes > 4 * 1024 * 1024) throw Error('size');
  const { content } = await getSubtitleContent(f.path, signal);
  signal.throwIfAborted();
  const doc = readDoc(content);
  if (!doc.cues.length || doc.cues.length > 20000) throw Error('size');
  const track = initial({ doc, name: f.path.split('/').pop()!, audio: [] }).tracks[0];
  if (!f.combined && f.language !== 'und') track.lang = f.language;
  return track;
}
const fileKey = (f: File, single: boolean) =>
  single
    ? f.path
    : [f.language, f.modifier, f.format, f.combined ? 'combined' : ''].filter(Boolean).join(' · ');
const available = (e: Entry) => e.files.filter(f => /\.(ass|srt)$/i.test(f.path));
function Season({ entries }: { entries: Entry[] }) {
  const { t } = useTranslation('common');
  const studio = useConfig().data?.studio_enabled;
  const [selection, select] = useState('');
  const [target, setTarget] = useState('');
  const [reference, setReference] = useState('');
  const [results, setResults] = useState<Result[]>([]);
  const [running, run] = useState(false);
  const cancel = useRef<AbortController | null>(null);
  useEffect(() => () => cancel.current?.abort(), []);
  const single = selection.startsWith('e');
  const groups = useMemo(() => {
    const seasons = new Map<number, Entry[]>();
    for (const entry of entries) {
      const group = seasons.get(entry.season);
      if (group) group.push(entry);
      else seasons.set(entry.season, [entry]);
    }
    return seasons;
  }, [entries]);
  const episodes = useMemo(
    () =>
      single
        ? entries.filter(e => 'e' + e.id === selection)
        : selection
          ? (groups.get(Number(selection.slice(1))) ?? [])
          : [],
    [single, entries, groups, selection]
  );
  const options = useMemo(
    () =>
      Array.from(groups, ([s, group]) => (
        <optgroup key={s} label={'S' + s}>
          {group.length > 1 && (
            <option value={'s' + s}>
              {t('studio.fullSeason')} {s}
            </option>
          )}
          {group.map(e => (
            <option key={e.id} value={'e' + e.id}>
              {e.label}
            </option>
          ))}
        </optgroup>
      )),
    [groups, t]
  );
  const choices = useMemo(
    () => Array.from(new Set(episodes.flatMap(e => available(e).map(f => fileKey(f, single))))),
    [episodes, single]
  );
  async function check() {
    const controller = new AbortController();
    cancel.current = controller;
    const { signal } = controller;
    const compare = choices.includes(reference);
    run(true);
    setResults([]);
    for (const e of episodes) {
      if (signal.aborted) break;
      const files = available(e);
      const matches = files.filter(f => fileKey(f, single) === target);
      const refs = files.filter(f => fileKey(f, single) === reference);
      const result: Result = { label: e.label, video: e.video };
      if (matches.length !== 1) result.error = matches.length ? 'ambiguousFile' : 'absentFile';
      else
        try {
          const track = await read(matches[0], signal);
          if (signal.aborted) break;
          result.path = matches[0].path;
          if (compare && refs.length !== 1) result.error = 'missingReference';
          let source;
          if (compare && refs.length === 1)
            try {
              source = await read(refs[0], signal);
            } catch {
              result.error = 'missingReference';
            }
          if (signal.aborted) break;
          result.report = analyze(track, findings(track), source);
        } catch {
          result.error = 'readFailed';
        }
      if (!signal.aborted) setResults(prev => [...prev, result]);
    }
    cancel.current = null;
    run(false);
  }
  return (
    <>
      <fieldset className="qa-summary" disabled={running}>
        <select
          value={episodes.length ? selection : ''}
          aria-label={t('studio.scope')}
          onChange={e => {
            select(e.target.value);
            setTarget('');
            setReference('');
            setResults([]);
          }}
        >
          <option value="">{t('studio.scope')}</option>
          {options}
        </select>
        {choices.length > 0 ? (
          <>
            <select
              aria-label={t('studio.qaTarget')}
              value={choices.includes(target) ? target : ''}
              onChange={e => {
                setTarget(e.target.value);
                setReference('');
                setResults([]);
              }}
            >
              <option value="">{t('studio.qaTarget')}</option>
              {choices.map(c => (
                <option key={c}>{c}</option>
              ))}
            </select>
            <select
              aria-label={t('studio.qaReference')}
              value={choices.includes(reference) ? reference : ''}
              onChange={e => {
                setReference(e.target.value);
                setResults([]);
              }}
            >
              <option value="">{t('studio.qaReference')}</option>
              {choices
                .filter(c => c !== target)
                .map(c => (
                  <option key={c}>{c}</option>
                ))}
            </select>
            <button disabled={!choices.includes(target)} onClick={check}>
              {t('studio.runAnalysis')}
            </button>
          </>
        ) : selection || !entries.length ? (
          <p>{t('studio.absentFile')}</p>
        ) : null}
      </fieldset>
      {(running || results.length > 0) && (
        <p role="status">
          {results.length} / {episodes.length} · {t('studio.findings')}{' '}
          {results.reduce((n, r) => n + (r.report?.notices.length ?? 0), 0)} ·{' '}
          {t('studio.incomplete')} {results.filter(r => r.error).length}{' '}
          {running && (
            <button
              onClick={() => {
                cancel.current?.abort();
              }}
            >
              {t('studio.stopScan')}
            </button>
          )}
        </p>
      )}
      {results.map((result, i) => (
        <ResultRow key={i} result={result} single={single} studio={!!studio} />
      ))}
    </>
  );
}
const ResultRow = memo(function ResultRow({
  result,
  single,
  studio,
}: {
  result: Result;
  single: boolean;
  studio: boolean;
}) {
  const { t } = useTranslation('common');
  const navigate = useNavigate();
  const [open, setOpen] = useState(single);
  const { label, path, report, error, video } = result;
  return (
    <details open={open} onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>
        {label} · {report?.notices.length} {error && t(`studio.${error}`)}
      </summary>
      {open && report && (
        <Report
          report={report}
          jump={
            studio
              ? n => navigate('/studio', { state: { studio: { path, video, at: n.start } } })
              : undefined
          }
        />
      )}
    </details>
  );
});
export default function LibraryAnalysis() {
  const { t } = useTranslation('common');
  const [params] = useSearchParams();
  const lib = useLibrary({
    sonarrInstance: params.get('sonarr'),
    radarrInstance: params.get('radarr'),
  });
  const [query, search] = useState('');
  const [item, pick] = useState<Title>();
  const [limit, more] = useState(40);
  const items = useTitles(lib.data, query);
  const files = useQuery({
    queryKey: ['analysis', item && titleKey(item)],
    enabled: !!item,
    queryFn: () => load(item!),
    retry: false,
  });
  return (
    <section className="qa-library">
      <h2>{t('studio.qaLibrary')}</h2>
      <p>{t('studio.qaHint')}</p>
      <input
        type="search"
        aria-label={t('studio.qaSearch')}
        placeholder={t('studio.qaSearch')}
        value={query}
        onChange={e => {
          search(e.target.value);
          more(40);
          pick(undefined);
        }}
      />
      {lib.isError || files.isError ? <p role="alert">{t('studio.scanFailed')}</p> : null}
      {(files.isLoading || (!item && lib.isLoading)) && <p role="status">…</p>}
      {!item ? (
        <div className="qa-titles">
          {items.slice(0, limit).map(x => (
            <button
              key={titleKey(x)}
              onClick={() => {
                search(x.title);
                pick(x);
              }}
            >
              {x.title} ({x.year}) · {!x.movie ? t('studio.qaSeries') : t('studio.qaMovie')}
            </button>
          ))}
          {limit < items.length && (
            <button onClick={() => more(limit + 40)}>{t('studio.moreAnalysis')}</button>
          )}
          {!items.length && !lib.isLoading && !lib.isError && t('studio.none')}
        </div>
      ) : (
        files.data && <Season entries={files.data} />
      )}
    </section>
  );
}
