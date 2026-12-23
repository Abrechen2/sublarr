import { useEffect, useRef, useState } from 'react';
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

type Title = { series: boolean; title: string; id: number; instance?: string | null };
type Entry = { label: string; season: number; files: File[]; video: string };
type Result = {
  label: string;
  path?: string;
  video: string;
  report?: ReturnType<typeof analyze>;
  error?: string;
};
async function load(item: Title): Promise<Entry[]> {
  const { id, instance } = item;
  if (!item.series) {
    const r = await listMovieSubtitles(id, instance);
    return [{ label: item.title, season: 0, files: r.subtitles, video: r.video_path }];
  }
  const [s, r] = await Promise.all([
    getSeriesDetail(id, instance),
    listSeriesSubtitles(id, instance),
  ]);
  return s.episodes
    .filter(e => e.has_file)
    .sort((a, b) => a.season - b.season || a.episode - b.episode)
    .map(e => ({
      label: 'S' + e.season + ' E' + e.episode + ' · ' + e.title,
      video: e.file_path,
      season: e.season,
      files: r.subtitles[String(e.id)] ?? [],
    }));
}
async function read(f: File) {
  if (f.size_bytes > 4 * 1024 * 1024) throw Error('size');
  const { content } = await getSubtitleContent(f.path);
  const doc = readDoc(content);
  if (!doc.cues.length || doc.cues.length > 20000) throw Error('size');
  const track = initial({ doc, name: f.path.split('/').pop()!, audio: [] }).tracks[0];
  if (!f.combined && f.language !== 'und') track.lang = f.language;
  return track;
}
function Season({ entries }: { entries: Entry[] }) {
  const { t } = useTranslation('common');
  const navigate = useNavigate();
  const studio = useConfig().data?.studio_enabled;
  const [selection, select] = useState('');
  const [target, setTarget] = useState('');
  const [reference, setReference] = useState('');
  const [results, setResults] = useState<Result[]>([]);
  const [running, run] = useState(false);
  const cancel = useRef(false);
  useEffect(
    () => () => {
      cancel.current = true;
    },
    []
  );
  const single = selection.startsWith('e');
  const episodes = single
    ? [entries[Number(selection.slice(1))]]
    : entries.filter(e => 's' + e.season === selection);
  const key = (f: File) =>
    single
      ? f.path
      : [f.language, f.modifier, f.format, f.combined ? 'combined' : '']
          .filter(Boolean)
          .join(' · ');
  const available = (e: Entry) => e.files.filter(f => /\.(ass|srt)$/i.test(f.path));
  const choices = Array.from(new Set(episodes.flatMap(e => available(e).map(key))));
  async function check() {
    cancel.current = false;
    run(true);
    setResults([]);
    for (const e of episodes) {
      if (cancel.current) break;
      const files = available(e);
      const matches = files.filter(f => key(f) === target);
      const refs = files.filter(f => key(f) === reference);
      const result: Result = { label: e.label, video: e.video };
      if (matches.length !== 1) result.error = matches.length ? 'ambiguousFile' : 'absentFile';
      else
        try {
          const track = await read(matches[0]);
          if (cancel.current) break;
          result.path = matches[0].path;
          if (reference && refs.length !== 1) result.error = 'missingReference';
          let source;
          if (reference && refs.length === 1)
            try {
              source = await read(refs[0]);
            } catch {
              result.error = 'missingReference';
            }
          result.report = analyze(track, findings(track), source);
        } catch {
          result.error = 'readFailed';
        }
      if (!cancel.current) setResults(prev => [...prev, result]);
    }
    run(false);
  }
  return (
    <>
      <fieldset className="qa-summary" disabled={running}>
        <select
          value={selection}
          aria-label={t('studio.scope')}
          onChange={e => {
            select(e.target.value);
            setTarget('');
            setReference('');
            setResults([]);
          }}
        >
          <option value="">{t('studio.scope')}</option>
          {Array.from(new Set(entries.map(e => e.season))).map(s => (
            <optgroup key={s} label={'S' + s}>
              {entries.filter(e => e.season === s).length > 1 && (
                <option value={'s' + s}>
                  {t('studio.fullSeason')} {s}
                </option>
              )}
              {entries.map(
                (e, i) =>
                  e.season === s && (
                    <option key={i} value={'e' + i}>
                      {e.label}
                    </option>
                  )
              )}
            </optgroup>
          ))}
        </select>
        {choices.length > 0 ? (
          <>
            <select
              aria-label={t('studio.qaTarget')}
              value={target}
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
              value={reference}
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
            <button disabled={!target} onClick={check}>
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
                cancel.current = true;
              }}
            >
              {t('studio.stopScan')}
            </button>
          )}
        </p>
      )}
      {results.map(({ label, path, report, error, video }, i) => (
        <details key={i} open={single}>
          <summary>
            {label} · {report?.notices.length} {error && t(`studio.${error}`)}
          </summary>
          {report && (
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
      ))}
    </>
  );
}
export default function LibraryAnalysis() {
  const { t } = useTranslation('common');
  const [params] = useSearchParams();
  const lib = useLibrary({
    sonarrInstance: params.get('sonarr'),
    radarrInstance: params.get('radarr'),
  });
  const [query, search] = useState('');
  const [item, pick] = useState<Title>();
  const items = [
    ...(lib.data?.series ?? []).map(x => ({ ...x, series: true })),
    ...(lib.data?.movies ?? []).map(x => ({ ...x, series: false })),
  ]
    .filter(x => x.title.toLowerCase().includes(query.toLowerCase()))
    .slice(0, 40);
  const files = useQuery({
    queryKey: ['analysis', item],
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
          pick(undefined);
        }}
      />
      {lib.isError || files.isError ? (
        <p role="alert">{t('studio.scanFailed')}</p>
      ) : lib.isLoading || files.isLoading ? (
        <p>…</p>
      ) : !item ? (
        <div className="qa-titles">
          {items.map((x, i) => (
            <button
              key={i}
              onClick={() => {
                search(x.title);
                pick(x);
              }}
            >
              {x.title} ({x.year}) · {x.series ? t('studio.qaSeries') : t('studio.qaMovie')}
            </button>
          ))}
        </div>
      ) : (
        files.data && <Season entries={files.data} />
      )}
    </section>
  );
}
