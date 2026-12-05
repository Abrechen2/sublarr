import { readFileSync, readdirSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { describe, it, expect } from 'vitest'
import { __unstable__loadDesignSystem } from 'tailwindcss'

// Review 5 #13: `text-danger`, `bg-bg` and `text-primary` were written in new
// components although the @theme in index.css defines no such colour (the real
// tokens are `error`, `page` and `foreground`). Tailwind emits nothing for an
// unknown class, so the text silently kept the inherited colour. Every colour
// utility written in a component must resolve against the real stylesheet.

const SRC = resolve(import.meta.dirname, '..')
const ROOT = resolve(SRC, '..')

// Utilities whose value is a theme token; a class with one of these prefixes
// that Tailwind cannot resolve names a token that does not exist.
const PREFIXES = [
  'text', 'bg', 'border', 'ring', 'divide', 'outline', 'fill', 'stroke', 'from', 'via', 'to',
  'placeholder', 'decoration', 'accent', 'caret', 'shadow', 'rounded',
]
const CANDIDATE = new RegExp(
  `^(?:[a-z0-9-]+:)*(?:${PREFIXES.join('|')})-[a-z](?:[a-z0-9-]*[a-z0-9])?(?:/\\d+)?$`,
)
// Words of that shape that are CSS property names in inline transitions, not classes.
const NOT_CLASSES = new Set(['border-color', 'outline-color', 'text-align', 'border-box'])

/** Comments talk about classes ("the accent-bg tint") without using them. */
function withoutComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|\s)\/\/.*$/gm, ' ')
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) {
      return name === '__tests__' || name === 'test' ? [] : sourceFiles(full)
    }
    return /\.tsx$/.test(name) && !/\.test\.tsx$/.test(name) ? [full] : []
  })
}

async function designSystem() {
  const css = readFileSync(join(SRC, 'index.css'), 'utf-8').replace(/@import "@fontsource[^;]+;/g, '')
  return __unstable__loadDesignSystem(css, {
    base: ROOT,
    loadStylesheet: async (id: string, base: string) => {
      const path =
        id === 'tailwindcss' ? join(ROOT, 'node_modules/tailwindcss/index.css') : resolve(base, id)
      return { path, base: dirname(path), content: readFileSync(path, 'utf-8') }
    },
  })
}

/** Class names index.css defines by hand (`.btn-primary { … }`). */
function handWrittenClasses(): Set<string> {
  const css = readFileSync(join(SRC, 'index.css'), 'utf-8')
  return new Set([...css.matchAll(/\.([a-zA-Z][\w-]*)/g)].map((m) => m[1]))
}

describe('theme tokens', () => {
  it('knows the real tokens and rejects the ones that were made up', async () => {
    const ds = await designSystem()
    const [error, page, foreground, danger, bg, primary] = ds.candidatesToCss([
      'text-error', 'bg-page', 'text-foreground', 'text-danger', 'bg-bg', 'text-primary',
    ])
    expect(error && page && foreground).toBeTruthy()
    expect([danger, bg, primary]).toEqual([null, null, null])
  })

  it('every colour utility in a component resolves against index.css', async () => {
    const ds = await designSystem()
    const own = handWrittenClasses()
    const seen = new Map<string, string>()
    for (const file of sourceFiles(SRC)) {
      for (const token of withoutComments(readFileSync(file, 'utf-8')).split(/[\s"'`{}()[\],;<>=?|&!+]+/)) {
        if (CANDIDATE.test(token) && !NOT_CLASSES.has(token) && !seen.has(token)) {
          seen.set(token, relative(SRC, file))
        }
      }
    }
    const tokens = [...seen.keys()]
    const css = ds.candidatesToCss(tokens)
    const unknown = tokens
      .filter((token, i) => css[i] === null && !own.has(token.split(':').pop()!.split('/')[0]))
      .map((token) => `${token} (${seen.get(token)})`)
    expect(unknown).toEqual([])
  })

  it('every CSS variable a component reads without a fallback is defined', () => {
    // `var(--bg-secondary)` was read in ten places but defined nowhere: the browser then
    // paints nothing, and a tooltip became see-through (Activity history, 2026-12-05).
    const css = readFileSync(join(SRC, 'index.css'), 'utf-8')
    const defined = new Set([...css.matchAll(/(--[a-z][a-z0-9-]*)\s*:/g)].map((m) => m[1]))
    const walk = (dir: string): string[] =>
      readdirSync(dir).flatMap((name) => {
        const full = join(dir, name)
        if (statSync(full).isDirectory()) return name === '__tests__' || name === 'test' ? [] : walk(full)
        return /\.(tsx?|css)$/.test(name) && !/\.test\.tsx?$/.test(name) ? [full] : []
      })
    const set = new Set<string>()
    const missing: string[] = []
    for (const file of walk(SRC)) {
      const source = readFileSync(file, 'utf-8')
      for (const m of source.matchAll(/'(--[a-z][a-z0-9-]*)'/g)) set.add(m[1]) // set from script
      for (const m of source.matchAll(/var\((--[a-z][a-z0-9-]*)\s*([,)])/g)) {
        if (m[2] === ')' && !defined.has(m[1])) missing.push(`${m[1]} in ${relative(SRC, file)}`)
      }
    }
    expect(missing.filter((x) => !set.has(x.split(' ')[0]))).toEqual([])
  })
})
