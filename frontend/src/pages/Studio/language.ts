/// <reference lib="es2022.intl" />
export type Direction = 'auto' | 'ltr' | 'rtl';
export const isTag = (s: string) =>
  s.length <= 63 &&
  /^[a-z]{2,3}(?:-[a-z]{4})?(?:-(?:[a-z]{2}|[0-9]{3}))?(?:-(?:[a-z0-9]{5,8}|[0-9][a-z0-9]{3}))*$/i.test(
    s
  );
// Browser locale data covers ISO 639-2 aliases, including bibliographic codes like ger.
export function spokenLanguage(tag?: string): string {
  if (!tag) return '';
  try {
    const base = new Intl.Locale(tag.trim().replaceAll('_', '-')).language;
    if (base === 'fil') return 'tl';
    if (base === 'nb' || base === 'nn') return 'no';
    if (base === 'haw' || base === 'yue') return base;
    return base?.length === 2 &&
      new Intl.DisplayNames(['en'], { type: 'language', fallback: 'none' }).of(base)
      ? base
      : '';
  } catch {
    return '';
  }
}

export function direction(lang: string, mode?: Direction): Direction {
  if (mode && mode !== 'auto') return mode;
  const [base, script] = lang.toLowerCase().split('-');
  if (script?.length === 4 && /^[a-z]+$/.test(script))
    return /^(arab|hebr|thaa|nkoo|adlm|syrc|rohg|samr|mand|mend|yezi)$/.test(script)
      ? 'rtl'
      : 'ltr';
  return /^(ar|ara|arb|fa|fas|per|ur|urd|he|heb|ps|pus|sd|snd|yi|yid|dv|div|ug|uig|ckb|syr|ks|bal|prs|pnb)$/.test(
    base
  )
    ? 'rtl'
    : 'auto';
}
type Segments = { segment: (s: string) => Iterable<{ index: number }> };
const Segmenter = (
  Intl as typeof Intl & {
    Segmenter?: new (lang: string, options: { granularity: string }) => Segments;
  }
).Segmenter;
const graphemes = Segmenter && new Segmenter('en', { granularity: 'grapheme' });
export function countText(text: string) {
  if (/^[\x20-\x7e\n]*$/.test(text)) return text.length;
  return graphemes ? Array.from(graphemes.segment(text)).length : Array.from(text).length;
}
export function boundary(s: string, pos: number) {
  if (pos <= 0 || pos >= s.length) return false;
  if (graphemes) {
    for (const x of graphemes.segment(s)) if (x.index >= pos) return x.index === pos;
    return false;
  }
  return !/[\uDC00-\uDFFF\u200d\p{Mark}]/u.test(s.charAt(pos)) && s.charAt(pos - 1) !== '\u200d';
}
export const encodings = [
  'utf-8',
  'utf-16le',
  'utf-16be',
  'windows-1250',
  'windows-1251',
  'windows-1252',
  'windows-1253',
  'windows-1254',
  'windows-1255',
  'windows-1256',
  'windows-1257',
  'windows-1258',
  'windows-874',
  'koi8-r',
  'koi8-u',
  'iso-8859-6',
  'iso-8859-8',
  'shift_jis',
  'euc-kr',
  'gb18030',
  'big5',
];
export function decodeFile(data: ArrayBuffer, encoding: string) {
  const b = new Uint8Array(data);
  if (b[0] === 255 && b[1] === 254) encoding = 'utf-16le';
  if (b[0] === 254 && b[1] === 255) encoding = 'utf-16be';
  if (b[0] === 239 && b[1] === 187 && b[2] === 191) encoding = 'utf-8';
  return new TextDecoder(encoding, { fatal: true }).decode(data);
}

// Flag likely model artefacts without rejecting names or normal CJK script combinations.
export function mixedScriptWord(text: string): boolean {
  for (const word of text.match(/[\p{L}\p{M}]+/gu) ?? []) {
    if (!/\p{L}/u.test(word)) continue;
    const letters = word.replace(/\p{M}/gu, '');
    if (/\p{Script=Arabic}/u.test(letters) && /\p{Script=Hebrew}/u.test(letters)) return true;
    if (/\p{Script=Cyrillic}/u.test(letters) && /\p{Script=Latin}/u.test(letters)) return true;
  }
  return false;
}
