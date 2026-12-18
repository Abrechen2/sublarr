import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// A chart's <Legend> is drawn after the chart body, so a tall tooltip (the
// per-day-by-category chart lists nine rows) ends up UNDER the legend text.
// Every recharts <Tooltip> therefore has to lift itself with wrapperStyle.
function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === '__tests__' ? [] : sourceFiles(path)
    return path.endsWith('.tsx') && !path.endsWith('.test.tsx') ? [path] : []
  })
}

describe('recharts tooltips', () => {
  it('lift every <Tooltip> above the legend with wrapperStyle', () => {
    const offenders: string[] = []
    for (const file of sourceFiles(join(__dirname, '..'))) {
      const text = readFileSync(file, 'utf8')
      if (!text.includes("from 'recharts'")) continue
      for (const match of text.matchAll(/<Tooltip\b[^>]*?(?:\{[^}]*\}[^>]*?)*\/?>/gs)) {
        if (!match[0].includes('wrapperStyle')) offenders.push(file.split('/src/')[1])
      }
    }
    expect(offenders).toEqual([])
  })
})
