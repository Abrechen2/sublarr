import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import ts from 'typescript'
import { describe, it, expect } from 'vitest'

// Forgejo #135: with the UI set to German many pages still showed English.
// Two ways that happened: text written straight into a component, and a German
// catalog entry that only repeats the English one.

const SRC = resolve(import.meta.dirname, '..')
const LOCALES = join(SRC, 'i18n/locales')

/** Words that read the same in German: products, formats and established terms. */
const SAME_IN_GERMAN = new Set(
  `ai alass anime anti api apprise arr ass audio auto backend backends backlog backup backups bak bazarr
  blacklist breadcrumb bulk cache captcha chapter circuit code col community cpu cron cue cues ct cutoff
  dashboard de details deutsch diff download downloads dubtitle editor embedded emby en engine episode event
  events export fallback ffprobe ffsubsync finalarr flags fmt forced format fps gb github global gpu hash
  health hi hook hooks https ids info integrations ip ips jellyfin jimaku karaoke key keyframes keys kodi
  label lang loop mb media migration mkv ms mt name navigation nfo ocr offline ollama ok online opensubtitles
  optional original orphan orphans pause pgs phase pin plex plugins port post premium processing profile
  provider providers radarr release remux score scan scans sdh settings sidecar signs songs sonarr specials
  srt standalone standard star start status studio sublarr subdl support sync syncs system tba test text
  translation memory scanner tv h ep se e s in thetvdb tier timeout timing tmdb track tvdb ui uptime upgrade url username vad version video vobsub vtt
  webhook webhooks samples update v whisper windows zoom abrechen com trash top mask manifest s n z min sec pm a b q x`.split(/\s+/),
)

/** Values that are data rather than prose: paths, URLs and code samples. */
const NOT_PROSE = /^(https?:\/\/|\/|[A-Z]:\\)|=\/|discord:\/\//

type Tree = { [k: string]: Tree | string }

function flatten(tree: Tree, prefix = ''): [string, string][] {
  return Object.entries(tree).flatMap(([k, v]) =>
    typeof v === 'string' ? [[prefix + k, v] as [string, string]] : flatten(v, `${prefix}${k}.`),
  )
}

function catalog(lang: string): Map<string, string> {
  return new Map(
    readdirSync(join(LOCALES, lang)).flatMap((file) =>
      flatten(JSON.parse(readFileSync(join(LOCALES, lang, file), 'utf-8')), `${file.slice(0, -5)}:`),
    ),
  )
}

function words(text: string): string[] {
  return text.replace(/\{\{[^}]*\}\}/g, ' ').toLowerCase().match(/[a-zäöüß]+/g) ?? []
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) return ['__tests__', 'test', 'i18n'].includes(name) ? [] : sourceFiles(full)
    return full.endsWith('.tsx') && !full.endsWith('.test.tsx') ? [full] : []
  })
}

const TEXT_ATTRIBUTE =
  /^(title|placeholder|label|alt|aria-label|description|message|subtitle|tooltip|hint|helpText|.*(Label|Title|Text|Message))$/

/** Literals that reach the screen from JSX: text nodes, text attributes, `{cond ? 'A' : 'B'}`. */
function hardcodedTexts(file: string): string[] {
  const source = ts.createSourceFile(file, readFileSync(file, 'utf-8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const found: string[] = []
  const report = (node: ts.Node, text: string) => {
    // Entities, units, placeholders and sample values are not language.
    const visible = text.replace(/&#?\w+;/g, ' ').trim()
    if (NOT_PROSE.test(visible) || visible.includes('://') || /[{}<>]|S\d\dE\d\d|^rgb|,\S/.test(visible)) return
    if (words(visible).every((w) => w.length < 3 || SAME_IN_GERMAN.has(w) || UNTRANSLATED_NAMES.has(w))) return
    const line = source.getLineAndCharacterOfPosition(node.getStart()).line + 1
    found.push(`${relative(SRC, file)}:${line} ${JSON.stringify(visible)}`)
  }
  const literals = (e: ts.Expression): ts.StringLiteralLike[] => {
    if (ts.isStringLiteralLike(e)) return [e]
    if (ts.isConditionalExpression(e)) return [...literals(e.whenTrue), ...literals(e.whenFalse)]
    if (ts.isBinaryExpression(e) && e.operatorToken.kind !== ts.SyntaxKind.AmpersandAmpersandToken) {
      return ['||', '??', '+'].includes(e.operatorToken.getText()) ? [...literals(e.left), ...literals(e.right)] : []
    }
    return []
  }
  const visit = (node: ts.Node) => {
    if (ts.isJsxText(node)) report(node, node.text)
    if (ts.isJsxExpression(node) && node.expression && !ts.isJsxAttribute(node.parent)) {
      literals(node.expression).forEach((l) => report(l, l.text))
    }
    if (ts.isJsxAttribute(node) && TEXT_ATTRIBUTE.test(node.name.getText()) && node.initializer) {
      const value = ts.isJsxExpression(node.initializer) ? node.initializer.expression : node.initializer
      if (value) literals(value as ts.Expression).forEach((l) => report(l, l.text))
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return found
}

/** Proper names and code identifiers that appear verbatim in the markup. */
const UNTRANSLATED_NAMES = new Set(
  `animetosho capmonster kitsunekko subsplease erai raws horriblesubs coalgirls webvtt ctrl esc und sublarr
  cps utc ghp english deutsch stdout stderr error exit_code exit mdash nbsp middot tsv imdb vip free def trash no subs kids`.split(/\s+/),
)

describe('German UI texts', () => {
  it('no German catalog entry merely repeats the English one', () => {
    const en = catalog('en')
    const untranslated = [...catalog('de')]
      .filter(([key, value]) => en.get(key) === value && !NOT_PROSE.test(value))
      .filter(([, value]) => words(value).some((w) => !SAME_IN_GERMAN.has(w)))
      .map(([key, value]) => `${key} = ${value}`)
    expect(untranslated).toEqual([])
  })

  it('no component writes English text into its markup', () => {
    expect(sourceFiles(SRC).flatMap(hardcodedTexts)).toEqual([])
  })
})

/** Namespaces each `t` of a file is bound to by `useTranslation('ns')`. */
function boundNamespaces(source: ts.SourceFile): Map<string, string[]> {
  const bound = new Map<string, string[]>()
  const visit = (node: ts.Node) => {
    if (
      ts.isVariableDeclaration(node) && ts.isObjectBindingPattern(node.name) && node.initializer &&
      ts.isCallExpression(node.initializer) && node.initializer.expression.getText() === 'useTranslation'
    ) {
      const [ns] = node.initializer.arguments
      for (const element of node.name.elements) {
        if ((element.propertyName ?? element.name).getText() !== 't') continue
        const name = element.name.getText()
        bound.set(name, [...(bound.get(name) ?? []), ns && ts.isStringLiteralLike(ns) ? ns.text : 'common'])
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return bound
}

/** `t('key', 'English default')` calls whose key no German catalog answers. */
function untranslatedDefaults(file: string, german: Set<string>): string[] {
  const source = ts.createSourceFile(file, readFileSync(file, 'utf-8'), ts.ScriptTarget.Latest, true)
  const bound = boundNamespaces(source)
  // A `t` handed in as a parameter: its namespace is not visible here, any one counts.
  const anywhere = new Set([...german].map((k) => k.slice(k.indexOf(':') + 1)))
  const found: string[] = []
  const visit = (node: ts.Node) => {
    if (ts.isCallExpression(node) && /^t([A-Z]\w*)?$/.test(node.expression.getText())) {
      const [key, fallback] = node.arguments
      if (key && fallback && ts.isStringLiteralLike(key) && ts.isStringLiteralLike(fallback) && /[a-z]{2}/i.test(fallback.text)) {
        const [explicit, path] = key.text.includes(':') ? key.text.split(':') : [undefined, key.text]
        const base = path.replace(/_(one|other)$/, '')
        const spaces = explicit ? [explicit] : bound.get(node.expression.getText())
        const has = (k: string) => (spaces ? spaces.some((ns) => german.has(`${ns}:${k}`)) : anywhere.has(k))
        if (![base, `${base}_one`, `${base}_other`].some(has)) {
          const line = source.getLineAndCharacterOfPosition(node.getStart()).line + 1
          found.push(`${relative(SRC, file)}:${line} ${key.text}`)
        }
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return found
}

describe('German UI texts: inline defaults', () => {
  it('every key with an English default has a German entry', () => {
    const german = new Set(catalog('de').keys())
    expect(sourceFiles(SRC).flatMap((file) => untranslatedDefaults(file, german))).toEqual([])
  })
})
