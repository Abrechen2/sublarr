import { ASS_HEADER } from '@/lib/subtitleUtils';
import type { Cue } from './document';

export type Point = { x: number; y: number };
type Style = {
  align: number;
  left: number;
  right: number;
  vertical: number;
  size: number;
  color: string;
};
const fallback: Style = { align: 2, left: 10, right: 10, vertical: 10, size: 20, color: '#ffffff' };
function alignment(value: number) {
  return Number.isInteger(value) && value >= 1 && value <= 9 ? value : 2;
}
export function geometry(source?: string[]) {
  let w = 0,
    h = 0,
    section = '',
    keys: string[] = [];
  const styles = new Map<string, Style>();
  for (const line of source ?? ASS_HEADER.split('\n')) {
    if (line.trim().startsWith('[')) section = line.trim().toLowerCase();
    if (section === '[script info]') {
      const res = /^\s*PlayRes([XY]):\s*(\d+)/i.exec(line);
      if (res && Number(res[2]) > 0 && Number.isSafeInteger(Number(res[2]))) {
        if (res[1].toLowerCase() === 'x') w = Number(res[2]);
        else h = Number(res[2]);
      }
    }
    if (section !== '[v4+ styles]') continue;
    if (/^format:/i.test(line))
      keys = line
        .slice(7)
        .toLowerCase()
        .split(',')
        .map(k => k.trim());
    if (!/^style:/i.test(line)) continue;
    const values = line
      .slice(6)
      .split(',')
      .map(v => v.trim());
    const get = (key: string, defaultValue: number) => {
      const n = Number(values[keys.indexOf(key)]);
      return Number.isFinite(n) && n >= 0 ? n : defaultValue;
    };
    styles.set(values[keys.indexOf('name')], {
      align: alignment(get('alignment', 2)),
      left: get('marginl', 10),
      right: get('marginr', 10),
      vertical: get('marginv', 10),
      size: get('fontsize', 20),
      color: cssColor(values[keys.indexOf('primarycolour')]) ?? fallback.color,
    });
  }
  // libass's missing PlayRes defaults, including its legacy 1280x1024 exception.
  if (!w && !h) {
    w = 384;
    h = 288;
  }
  if (!w) w = h === 1024 ? 1280 : Math.max(1, Math.trunc((h * 4) / 3));
  if (!h) h = w === 1280 ? 1024 : Math.max(1, Math.trunc((w * 3) / 4));
  return { w, h, styles, source };
}
export type Geometry = ReturnType<typeof geometry>;
export function anchor(align: number) {
  return { x: ((align - 1) % 3) / 2, y: 1 - Math.floor((align - 1) / 3) / 2 };
}
export function preset(g: Geometry, align: number) {
  const a = anchor(align);
  return { x: Math.round(g.w * (0.06 + 0.88 * a.x)), y: Math.round(g.h * (0.08 + 0.84 * a.y)) };
}
const blocks = /\{[^{}]*\}/g;
const position = /\\(pos|move)\s*\(([^()]*)\)/gi;
const override = /\\an([1-9])(?!\d)/i;
const legacy = /\\a(10|11|[1-3579]|6)(?!\d)/i;
const legacyMap: Record<number, number> = {
  1: 1,
  2: 2,
  3: 3,
  5: 7,
  6: 8,
  7: 9,
  9: 4,
  10: 5,
  11: 6,
};

export function placement(g: Geometry, c: Cue, ms: number) {
  const fields = c.meta
    ? ['', '', '', ...c.meta]
    : c.row !== undefined
      ? g.source?.[c.row].split(',', 9)
      : undefined;
  const style =
    g.styles.get(fields?.[3]?.trim() ?? 'Default') ?? g.styles.get('Default') ?? fallback;
  const tags = (c.text.match(blocks) ?? []).join('');
  const align = alignment(
    Number(override.exec(tags)?.[1]) || legacyMap[Number(legacy.exec(tags)?.[1])] || style.align
  );
  const a = anchor(align);
  const margin = Number(fields?.[7]) || style.vertical;
  const origin = {
    x:
      a.x === 0
        ? Number(fields?.[5]) || style.left
        : a.x === 1
          ? g.w - (Number(fields?.[6]) || style.right)
          : g.w / 2,
    y: a.y === 0 ? margin : a.y === 1 ? g.h - margin : g.h / 2,
  };
  const matches = Array.from(tags.matchAll(position));
  const tag = matches[0];
  const motion = tag?.[1].toLowerCase() === 'move';
  const values = tag?.[2].split(',').map(s => s.trim()) ?? [];
  const nums = values.map(Number);
  const unsafe =
    matches.length > 1 ||
    (tags.match(/\\(?:an\d+|a\d+)/gi)?.length ?? 0) > 1 ||
    (tags.match(/\\(?:pos|move)\b/gi)?.length ?? 0) !== matches.length ||
    /\\p\s*[1-9]|\\t\s*\([^}]*\\(?:pos|move|an\d)/i.test(tags) ||
    /^(banner|scroll)/i.test(fields?.[8]?.trim() ?? '') ||
    !!(
      tag &&
      (!(motion ? [4, 6] : [2]).includes(nums.length) ||
        values.some(s => !/^[-+]?(?:\d+\.?\d*|\.\d+)$/.test(s) || !Number.isFinite(Number(s))))
    ) ||
    /[{}]/.test(c.text.replace(blocks, ''));
  let point = origin;
  if (tag && !unsafe) {
    point = { x: nums[0], y: nums[1] };
    if (motion) {
      const start = nums[4] ?? 0,
        end = nums[5] || c.end - c.start;
      const t = Math.max(0, Math.min(1, (ms - c.start - start) / Math.max(1, end - start)));
      point = { x: nums[0] + (nums[2] - nums[0]) * t, y: nums[1] + (nums[3] - nums[1]) * t };
    }
  }
  return {
    point,
    align,
    motion,
    unsafe,
    ...appearance(c.text, style),
    explicit: !!tag,
    values,
    hasAlign: override.test(tags) || legacy.test(tags),
  };
}
type Placement = ReturnType<typeof placement>;
const round = (v: number) => Math.round(v * 100) / 100;
export function positionText(text: string, p: Placement, target: Point, align?: number) {
  if (p.unsafe || !Number.isFinite(target.x) || !Number.isFinite(target.y)) return text;
  let tag = '\\pos(' + round(target.x) + ',' + round(target.y) + ')';
  if (p.motion) {
    const coords = p.values.map((n, i) =>
      i > 3 ? n : round(Number(n) + (i % 2 === 0 ? target.x - p.point.x : target.y - p.point.y))
    );
    tag = '\\move(' + coords.join(',') + ')';
  }
  const an = align ? '\\an' + align : '';
  const updated = text.replace(blocks, b => {
    const placed = b.replace(position, () => tag);
    return an ? placed.replace(override, an).replace(legacy, an) : placed;
  });
  const prefix = (p.hasAlign ? '' : an) + (p.explicit ? '' : tag);
  return prefix ? '{' + prefix + '}' + updated : updated;
}
export function resetPosition(text: string) {
  return text.replace(blocks, b => {
    const clean = b.replace(position, '').replace(override, '').replace(legacy, '');
    return clean === '{}' ? '' : clean;
  });
}

function cssColor(raw?: string) {
  const hex = /^&H(?:[0-9a-f]{2})?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})&?$/i.exec(raw ?? '');
  return hex ? '#' + (hex[3] + hex[2] + hex[1]).toLowerCase() : undefined;
}
const sizeTag = /\\fs(\d+(?:\.\d+)?)(?=\\|$|\})/i;
const colorTag = /\\1?c(&H[0-9a-f]{6}&)(?=\\|$|\})/i;
function appearance(text: string, style: Style) {
  const lead = text.match(/^(?:\{[^{}]*\})+/)?.[0] ?? '';
  const inherited = lead.match(sizeTag);
  const color = lead.match(colorTag);
  const rest = text.slice(lead.length).match(blocks)?.join('') ?? '';
  // Expose only overrides that affect the whole line. Preserve inline runs and transforms.
  const other = lead.replace(sizeTag, '').replace(colorTag, '') + rest;
  const mixed = /\\(?:fs(?![cp])|1?c(?!lip)|r|t\s*\()/i.test(other);
  return {
    size: Number(inherited?.[1]) || style.size,
    color: cssColor(color?.[1]) ?? style.color,
    mixed,
    overridden: !!(inherited || color),
  };
}
export function styleText(text: string, change: { size: number } | { color: string } | 'reset') {
  const lead = text.match(/^(?:\{[^{}]*\})+/)?.[0] ?? '';
  if (appearance(text, fallback).mixed) return text;
  if (change === 'reset') {
    return (
      lead.replace(sizeTag, '').replace(colorTag, '').replace(/\{\}/g, '') + text.slice(lead.length)
    );
  }
  let tag: string;
  let match: RegExp;
  if ('size' in change) {
    if (!Number.isFinite(change.size) || change.size <= 0 || change.size > 1000) return text;
    match = sizeTag;
    tag = '\\fs' + change.size;
  } else {
    const c = change.color;
    if (!/^#[a-f\d]{6}$/i.test(c)) return text;
    match = colorTag;
    tag = '\\1c&H' + (c.slice(5) + c.slice(3, 5) + c.slice(1, 3)).toUpperCase() + '&';
  }
  return match.test(lead)
    ? lead.replace(match, () => tag) + text.slice(lead.length)
    : '{' + tag + '}' + text;
}
