import { withBase } from '@/basePath';
import { useMemo, useState, useEffect } from 'react';
import { TimingAssistant } from './TimingAssistant';
import { useTranslation } from 'react-i18next';
import { align, linkedTimes, profiles, plainExport, destinations, type Profile } from './delivery';
import { time, visible, type Cue } from './document';
import { isTag } from './language';
import type { Track } from './workspace';

type Props = {
  panel?: string;
  video?: string;
  audio: number;
  audioLabel?: string;
  audioLanguage?: string;
  pause: () => void;
  track: Track;
  parent?: Track;
  now: number;
  loaded: boolean;
  issues: number;
  move: (i: number) => void;
  edit: (c: Cue[]) => void;
  update: (p: Partial<Track>) => void;
};
export function Delivery({
  panel,
  video,
  audio,
  audioLabel,
  audioLanguage,
  pause,
  track,
  parent,
  now,
  loaded,
  issues,
  move,
  edit,
  update,
}: Props) {
  const { t } = useTranslation('common');
  const {
    doc: { cues },
    index,
    lang,
    role,
  } = track;
  const [first, setFirst] = useState(0),
    [last, setLast] = useState(cues.length - 1);
  const [x, setX] = useState(cues[0].start),
    [y, setY] = useState(cues.at(-1)!.start);
  const [mode, choose] = useState<'manual' | 'linked' | 'audio'>(video ? 'audio' : 'manual');
  const [open, expand] = useState(false);
  const [format, setFormat] = useState<'srt' | 'vtt'>('srt');
  const [site, select] = useState<keyof typeof destinations>('opensubtitles');
  const [release, setRelease] = useState('');
  const [credit, setCredit] = useState('');
  const [origin, source] = useState(track.model ? 'machine' : 'unknown');
  const [rights, allow] = useState(false);
  useEffect(() => allow(false), [cues, lang, role, format, release, credit, panel, site, origin]);
  const [showSync, show] = useState(false);
  const preview = useMemo(() => {
    if (!open) return;
    try {
      return plainExport(cues, format);
    } catch {
      return;
    }
  }, [open, cues, format]);
  const adjusted = useMemo(
    () =>
      !showSync || mode === 'audio'
        ? undefined
        : mode === 'linked'
          ? linkedTimes(track, parent)
          : align(cues, cues[first]?.start, cues[last]?.start, x, y),
    [mode, track, parent, cues, x, y, first, last, showSync]
  );
  const diff = adjusted?.flatMap((c, i) =>
    c.start !== cues[i].start || c.end !== cues[i].end ? [i] : []
  );
  function download() {
    if (!preview) return;
    const a = document.createElement('a');
    a.download =
      'subtitle.' +
      (isTag(lang) ? lang : 'und') +
      (role === 'dialog' ? '' : '.' + role) +
      '.' +
      format;
    a.href = URL.createObjectURL(new Blob([preview], { type: 'text/plain;charset=utf-8' }));
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  }
  return (
    <div className="st-delivery" hidden={panel !== 'export' && panel !== 'repair'}>
      <details
        className="st-box"
        hidden={panel !== 'repair'}
        open={panel === 'repair'}
        onToggle={e => show(e.currentTarget.open)}
      >
        <summary>
          {t('studio.qualityTiming')} · {issues}
        </summary>
        <div className="st-row">
          <label>
            {t('studio.profile')}{' '}
            <select
              value={track.profile ?? 'standard'}
              onChange={e => update({ profile: e.target.value as Profile })}
            >
              {Object.entries(profiles).map(([id, [cps, length]]) => (
                <option key={id} value={id}>
                  {t(`studio.${id}`)} · {cps} {t('studio.cps')} · {length} {t('studio.perLine')}
                </option>
              ))}
            </select>
          </label>
          {mode !== 'audio' &&
            Array.from(new Set([0, Math.floor(cues.length / 2), cues.length - 1])).map(i => (
              <button key={i} onClick={() => move(i)}>
                #{i + 1} · {time(cues[i].start)}
              </button>
            ))}
          <select
            aria-label={t('studio.adjustTiming')}
            value={mode}
            onChange={e => choose(e.target.value as typeof mode)}
          >
            {video && <option value="audio">{t('studio.timingMode')}</option>}
            <option value="manual">{t('studio.twoPoints')}</option>
            {parent && <option value="linked">{t('studio.autoLinked')}</option>}
          </select>
          <small>{t('studio.lockSkip')}</small>
        </div>
        {mode === 'audio' && video && panel === 'repair' && (
          <TimingAssistant
            key={JSON.stringify([video, audio, track.id, track.role])}
            video={video}
            audio={audio}
            label={audioLabel}
            language={audioLanguage}
            pause={pause}
            track={track}
            edit={edit}
            move={move}
            manual={shift => {
              setFirst(0);
              setLast(cues.length - 1);
              setX(cues[0].start + shift);
              setY(cues.at(-1)!.start + shift);
              choose('manual');
            }}
          />
        )}
        {mode === 'manual' && (
          <>
            <details>
              <summary>{t('studio.roleDetails')}</summary>
              <p>{t('studio.syncHow')}</p>
            </details>
            {[first, last].map((n, i) => (
              <div className="st-row" key={i}>
                <strong>{i ? 'B' : 'A'}</strong>
                <button
                  onClick={() => {
                    (i ? setLast : setFirst)(index);
                    (i ? setY : setX)(loaded ? now : cues[index].start);
                  }}
                >
                  {t('studio.anchor')} #{index + 1}
                </button>
                <span>
                  #{n + 1} · {cues[n] ? time(cues[n].start) : '—'} →{' '}
                </span>
                <input
                  aria-label={i ? 'B (ms)' : 'A (ms)'}
                  type="number"
                  min={0}
                  step={1}
                  value={i ? y : x}
                  onChange={e => (i ? setY : setX)(e.target.valueAsNumber)}
                />{' '}
                ms
              </div>
            ))}
          </>
        )}
        {adjusted && diff ? (
          <>
            <div className="st-scroll">
              {diff.map(i => (
                <div key={i}>
                  #{i + 1} · {time(cues[i].start)} → {time(adjusted[i].start)} /{' '}
                  {time(adjusted[i].end)} · <bdi>{visible(cues[i].text)}</bdi>
                </div>
              ))}
            </div>
            <button
              disabled={!diff.length}
              onClick={() => {
                if (confirm(t('studio.applySync'))) edit(adjusted);
              }}
            >
              {t('studio.adjustTiming')} ({diff.length})
            </button>
          </>
        ) : (
          showSync && mode !== 'audio' && <small>{t('studio.syncInvalid')}</small>
        )}
      </details>
      <details
        className="st-box"
        hidden={panel !== 'export'}
        open={panel === 'export'}
        onToggle={e => expand(e.currentTarget.open)}
      >
        <summary>{t('studio.fileTools')}</summary>
        {open && (
          <>
            <div className="st-row">
              <select
                aria-label={t('studio.plainFormat')}
                value={format}
                onChange={e => setFormat(e.target.value as typeof format)}
              >
                <option value="srt">SRT</option>
                <option value="vtt">WebVTT</option>
              </select>
              <button onClick={download} disabled={!preview}>
                {format.toUpperCase()} · {t('studio.export')}
              </button>
            </div>
            <small>{t('studio.noStyles')}</small>
            {preview ? (
              <textarea
                dir="auto"
                aria-label={t('studio.previewPlain')}
                readOnly
                rows={5}
                value={preview}
              />
            ) : (
              <p role="alert">{t('studio.cannotPlain')}</p>
            )}
            {localStorage.getItem('studio.publishing') !== 'yes' ? (
              <p className="st-hint">
                <b>{t('studio.providerUpload')}</b> · {t('studio.uploadGuide')}{' '}
                <a
                  href={withBase('/settings/subtitles/studio')}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {t('studio.enablePublishing')}
                </a>
              </p>
            ) : (
              <details>
                <summary>{t('studio.providerUpload')}</summary>
                <p className="st-hint">{t('studio.uploadGuide')}</p>
                <details>
                  <summary>{t('studio.roleDetails')}</summary>
                  <p>{t('studio.shareInfo')}</p>
                </details>
                <select
                  aria-label={t('studio.website')}
                  value={site}
                  onChange={e => {
                    select(e.target.value as typeof site);
                    allow(false);
                  }}
                >
                  {Object.keys(destinations).map(key => (
                    <option key={key} value={key}>
                      {
                        (
                          {
                            opensubtitles: 'OpenSubtitles',
                            subdl: 'SubDL',
                            subsource: 'SubSource',
                            youtube: 'YouTube Studio',
                            amara: 'Amara',
                          } as Record<string, string>
                        )[key]
                      }
                    </option>
                  ))}
                </select>
                <div className="st-row">
                  <input
                    placeholder={t('studio.releaseName')}
                    aria-label={t('studio.releaseName')}
                    value={release}
                    onChange={e => setRelease(e.target.value)}
                  />
                  <input
                    placeholder={t('studio.credit')}
                    aria-label={t('studio.credit')}
                    value={credit}
                    onChange={e => setCredit(e.target.value)}
                  />
                  <select
                    aria-label={t('studio.origin')}
                    value={origin}
                    onChange={e => {
                      source(e.target.value);
                      allow(false);
                    }}
                  >
                    {['unknown', 'manual', 'machine', 'assisted'].map(o => (
                      <option key={o} value={o}>
                        {t(`studio.${o}`)}
                      </option>
                    ))}
                  </select>
                </div>
                <textarea
                  readOnly
                  aria-label={t('studio.infoCopy')}
                  rows={2}
                  value={[release, lang, t(`studio.${role}`), credit, t(`studio.${origin}`)]
                    .filter(Boolean)
                    .join(' · ')}
                />
                {issues > 0 && (
                  <p className="st-alert">
                    {t('studio.issues')} · {issues}
                  </p>
                )}
                {site === 'subsource' && (
                  <a href="https://subsource.net/terms" rel="noopener noreferrer" target="_blank">
                    {t('studio.siteRules')}
                  </a>
                )}
                <div className="st-row">
                  <label>
                    <input
                      type="checkbox"
                      checked={rights}
                      onChange={e => allow(e.target.checked)}
                    />{' '}
                    {t('studio.rights')}
                  </label>
                  {rights && origin !== 'unknown' && isTag(lang) && preview ? (
                    <>
                      <button onClick={download}>
                        {t('studio.export')} ({format.toUpperCase()})
                      </button>
                      <a target="_blank" rel="noopener noreferrer" href={destinations[site]}>
                        {t('studio.openWebsite')} ↗
                      </a>
                    </>
                  ) : (
                    <small>{t('studio.needShare')}</small>
                  )}
                </div>
              </details>
            )}
          </>
        )}
      </details>
    </div>
  );
}
