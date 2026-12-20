import { useQuery } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '@/api/core';
import { ASS_HEADER } from '@/lib/subtitleUtils';
import { dialogue, editDialogue, serialize, type Cue, type TrackDoc } from './document';
import { geometry, placement } from './placement';
import { properties, override, motion, syllables, karaoke } from './effects';
import type { Track } from './workspace';
import type { Project } from './index';

export function Design({
  cue,
  doc,
  patch,
  update,
  project,
}: {
  cue: Cue;
  doc: TrackDoc;
  patch: (v: Partial<Cue>) => void;
  update: (v: Partial<Track>) => void;
  project: Project;
}) {
  const { t } = useTranslation('common');
  const g = useMemo(() => geometry(doc.ass), [doc.ass]);
  const p = placement(g, cue, cue.start);
  const original = cue.row === undefined ? undefined : doc.ass?.[cue.row].split(',');
  const meta = cue.meta ?? original?.slice(3, 9) ?? ['Default', '', '0', '0', '0', ''];
  const [coords, setCoords] = useState([
    Number(p.values[2] ?? p.point.x),
    Number(p.values[3] ?? p.point.y),
  ]);
  const [box, setBox] = useState([20, 20, 60, 30]);
  const { data: ocr = [] } = useQuery({
    queryKey: ['studio', 'ocr-languages'],
    queryFn: async () => (await api.get<string[]>('/studio/ocr-languages')).data,
    enabled: !!project.video,
    staleTime: Infinity,
  });
  const [chosen, setLang] = useState('');
  const lang = ocr.includes(chosen) ? chosen : ocr.includes('jpn') ? 'jpn' : (ocr[0] ?? '');
  const [img, setImg] = useState('');
  const [message, setMessage] = useState('');
  const [scan, setScan] = useState('');
  const [busy, setBusy] = useState(false);
  const [words, setWords] = useState(() => syllables(cue));
  const [styleName, name] = useState('');
  const [font, setFont] = useState('Arial');
  const [fade, setFade] = useState(180);
  const [refTime, setTime] = useState(0);
  const at = cue.start + Math.round(((cue.end - cue.start - 1) * refTime) / 100);
  useEffect(() => {
    setImg('');
    setWords(syllables(cue));
    setScan('');
  }, [cue]);
  async function checkFont() {
    setBusy(true);
    try {
      const { data } = await api.post('/studio/font', { family: font, text: dialogue(cue.text) });
      setMessage(t('studio.glyphs', { name: data.family, missing: data.missing || '—' }));
    } catch {
      setMessage(t('studio.noResult'));
    } finally {
      setBusy(false);
    }
  }
  const setText = (text: string) => {
    if (cue.text === text) {
      setMessage(t('studio.unchanged'));
      return;
    }
    setMessage('');
    patch({ text, positioned: true });
  };
  useEffect(() => {
    setImg('');
    setScan('');
  }, [cue.text, doc.ass, at]);
  const metaField = (i: number, value: string) =>
    patch({ meta: meta.map((m, j) => (i === j ? value.replace(/[,\r\n]/g, '') : m)) });
  const list = Array.from(g.styles.keys());
  const fontOk = font.trim() && !/[{}\\,\r\n]/.test(font);
  function addStyle() {
    if (
      !styleName.trim() ||
      /[{}\\,\r\n]/.test(styleName) ||
      !fontOk ||
      list.includes(styleName.trim())
    )
      return;
    const ass = (doc.ass ?? ASS_HEADER.trimEnd().split('\n')).slice();
    const pos = ass.findIndex(s => /^Format:\s*Name,\s*Fontname,\s*Fontsize,/i.test(s));
    if (pos < 0 || ass[pos].split(',').length !== 23) {
      setMessage(t('studio.unsafe'));
      return;
    }
    const line = ASS_HEADER.split('\n')
      .find(l => l.startsWith('Style:'))!
      .split(',');
    line[0] = 'Style: ' + styleName.trim();
    line[1] = font;
    line[2] = String(p.size);
    line[3] = '&H00' + p.color.slice(5) + p.color.slice(3, 5) + p.color.slice(1, 3);
    ass.splice(pos + 1, 0, line.join(','));
    update({
      doc: {
        ...doc,
        ass,
        cues: doc.cues.map(c => ({
          ...c,
          row: c.row !== undefined && c.row > pos ? c.row + 1 : c.row,
          meta: c === cue ? [styleName.trim(), ...meta.slice(1)] : c.meta,
        })),
      },
    });
    name('');
  }
  async function frame(mode: 'preview' | 'scan' | 'track' | 'raw') {
    setBusy(true);
    setMessage('');
    setScan('');
    try {
      const base = { path: project.video, start_ms: mode === 'track' ? cue.start : at };
      if (mode === 'preview' || mode === 'raw') {
        const rows = doc.cues.filter(c => c.start <= at && c.end > at);
        const script =
          mode === 'raw'
            ? ''
            : serialize({ ...doc, cues: rows }, 'ass').replace(
                /^\[(?:Fonts|Graphics)\][\s\S]*?(?=^\[|(?![\s\S]))/gim,
                ''
              );
        const result = await api.post<Blob>(
          '/studio/frame',
          { ...base, script },
          { responseType: 'blob', timeout: 45000 }
        );
        // The application permits inline image data but blocks blob image URLs.
        if (result.data.type !== 'image/png') throw Error('frame');
        const url = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result));
          reader.onerror = () => reject(reader.error);
          reader.readAsDataURL(result.data);
        });
        setImg(url);
      } else {
        const { data } = await api.post(
          '/studio/frame',
          { ...base, box, language: lang, end_ms: mode === 'track' ? cue.end - 1 : undefined },
          { timeout: 50000 }
        );
        if (mode === 'scan') {
          setScan(data.text.replace(/[{}\\]/g, ''));
          if (!data.text) setMessage(t('studio.noResult'));
        } else {
          setCoords([Math.round(p.point.x + g.w * data.dx), Math.round(p.point.y + g.h * data.dy)]);
          setMessage(t('studio.match', { score: Math.round(data.score * 100) }));
        }
      }
    } catch {
      setMessage(t('studio.noResult'));
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="st-design">
      <summary>{t('studio.design')}</summary>
      <fieldset disabled={cue.locked || busy}>
        <div className="st-ai-fields">
          <label>
            {t('studio.style')}
            <select value={meta[0]} onChange={e => metaField(0, e.target.value)}>
              {Array.from(new Set([meta[0], ...list])).map(x => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          <label>
            {t('studio.speaker')}
            <input value={meta[1]} onChange={e => metaField(1, e.target.value)} />
          </label>
          <label>
            {t('studio.layer')}
            <input
              type="number"
              min={0}
              value={cue.layer ?? Number(original?.[0].split(':')[1] || 0)}
              onChange={e => patch({ layer: Math.max(0, Math.floor(Number(e.target.value))) })}
            />
          </label>
          {[2, 3, 4].map((n, i) => (
            <label key={n}>
              {t(`studio.margin${i}`)}
              <input
                type="number"
                min={0}
                value={meta[n]}
                onChange={e =>
                  metaField(n, String(Math.max(0, Math.round(Number(e.target.value)))))
                }
              />
            </label>
          ))}
        </div>
        <div className="st-row">
          <input
            placeholder={t('studio.font')}
            aria-label={t('studio.font')}
            value={font}
            onChange={e => setFont(e.target.value)}
          />
          <button disabled={!fontOk} onClick={() => setText(override(cue.text, 'fn', font))}>
            {t('studio.setFont')}
          </button>
          <button disabled={!fontOk || busy} onClick={checkFont}>
            {t('studio.fontTest')}
          </button>
          <input
            placeholder={t('studio.styleName')}
            value={styleName}
            onChange={e => name(e.target.value)}
          />
          <button disabled={!styleName.trim()} onClick={addStyle}>
            {t('studio.addStyle')}
          </button>
        </div>
        <details>
          <summary>{t('studio.effects')}</summary>
          <div className="st-effects">
            {Object.entries(properties).map(([k, [min, max, base]]) => {
              const val = cue.text.match(new RegExp('\\\\' + k + '(-?[0-9.]+)'))?.[1] ?? base;
              return (
                <label key={k}>
                  {t(`studio.${k}`)}
                  <input
                    key={val}
                    type="number"
                    min={min}
                    max={max}
                    defaultValue={val}
                    onBlur={e => {
                      if (e.target.value !== String(val) && e.target.validity.valid)
                        setText(override(cue.text, k, e.target.value));
                    }}
                  />
                </label>
              );
            })}
          </div>
          <div className="st-row">
            <input
              type="number"
              aria-label="ms"
              min={0}
              value={fade}
              onChange={e => setFade(Math.max(0, Number(e.target.value)))}
            />
            <button
              onClick={() => setText(override(cue.text, 'fad', '(' + fade + ',' + fade + ')'))}
            >
              {t('studio.fade')}
            </button>
            <button onClick={() => setText('{\\t(0,' + fade + ',\\fscx120\\fscy120)}' + cue.text)}>
              {t('studio.zoom')}
            </button>
          </div>
        </details>
        <details>
          <summary>{t('studio.signTools')}</summary>
          <small>{t('studio.region')}</small>
          <div className="st-effects">
            {box.map((v, i) => (
              <label key={i}>
                {['X', 'Y', '↔', '↕'][i]} %
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={v}
                  onChange={e => setBox(box.map((n, j) => (i === j ? Number(e.target.value) : n)))}
                />
              </label>
            ))}
          </div>
          <div className="st-row">
            <button
              onClick={() =>
                setText(
                  override(
                    cue.text,
                    'clip',
                    '(' +
                      [box[0] * g.w, box[1] * g.h, (box[0] + box[2]) * g.w, (box[1] + box[3]) * g.h]
                        .map(x => Math.round(x / 100))
                        .join(',') +
                      ')'
                  )
                )
              }
            >
              {t('studio.clip')}
            </button>
            {project.video && (
              <>
                <select aria-label="OCR" value={lang} onChange={e => setLang(e.target.value)}>
                  {ocr.map(code => (
                    <option key={code}>{code}</option>
                  ))}
                </select>
                <button onClick={() => frame('raw')}>{t('studio.rawFrame')}</button>
                <button disabled={!lang} onClick={() => frame('scan')}>
                  OCR
                </button>
                <button onClick={() => frame('track')}>{t('studio.trackSign')}</button>
              </>
            )}
          </div>
          {scan && (
            <>
              <textarea value={scan} onChange={e => setScan(e.target.value)} />
              <button onClick={() => setText(editDialogue(cue.text, scan))}>
                {t('studio.applyDraft')}
              </button>
            </>
          )}
          <div className="st-row">
            {coords.map((v, i) => (
              <label key={i}>
                {i ? 'Y' : 'X'}
                <input
                  type="number"
                  value={v}
                  onChange={e =>
                    setCoords(coords.map((x, j) => (i === j ? Number(e.target.value) : x)))
                  }
                />
              </label>
            ))}
            <button onClick={() => setText(motion(g, cue, coords[0], coords[1]))}>
              {t('studio.moveEnd')}
            </button>
          </div>
        </details>
        <details>
          <summary>{t('studio.karaoke')}</summary>
          <small>{t('studio.syllables')}</small>
          <button onClick={() => setWords(syllables(cue))}>{t('studio.reload')}</button>
          {words.map((w, i) => (
            <div className="st-row" key={i}>
              <input
                value={w.text}
                onChange={e =>
                  setWords(words.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))
                }
              />
              <input
                aria-label="cs"
                type="number"
                min={1}
                value={w.time}
                onChange={e =>
                  setWords(
                    words.map((x, j) => (j === i ? { ...x, time: Number(e.target.value) } : x))
                  )
                }
              />
              <button onClick={() => setWords(words.filter((_, j) => j !== i))}>−</button>
            </div>
          ))}
          <div className="st-row">
            <button onClick={() => setWords([...words, { text: '', time: 1, type: 'kf' }])}>
              +
            </button>
            <button
              onClick={() => {
                try {
                  setText(karaoke(cue, words));
                } catch {
                  setMessage(t('studio.invalid'));
                }
              }}
            >
              {t('studio.applyDraft')}
            </button>
          </div>
        </details>
      </fieldset>
      {project.video && (
        <div className="st-row">
          <input
            aria-label={t('studio.refTime')}
            type="range"
            min={0}
            max={100}
            value={refTime}
            onChange={e => setTime(Number(e.target.value))}
          />
          <button disabled={busy} onClick={() => frame('preview')}>
            {busy ? t('studio.loading') : t('studio.reference')}
          </button>
        </div>
      )}
      {img && <img src={img} alt={t('studio.reference')} />}
      {message && <small role="status">{message}</small>}
    </details>
  );
}
