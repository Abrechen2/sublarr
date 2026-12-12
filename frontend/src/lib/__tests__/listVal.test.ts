import { describe, it, expect } from 'vitest'
import { listVal } from '../configUtils'

describe('listVal', () => {
  it('returns a real array as is, trimmed', () => {
    expect(listVal({ k: ['en', ' ja '] }, 'k')).toEqual(['en', 'ja'])
  })

  it('reads the Python repr the generic config writer stores', () => {
    expect(listVal({ k: "['ja', 'en']" }, 'k')).toEqual(['ja', 'en'])
  })

  it('reads a JSON array string and a comma separated string', () => {
    expect(listVal({ k: '["ar","ru"]' }, 'k')).toEqual(['ar', 'ru'])
    expect(listVal({ k: 'de, en' }, 'k')).toEqual(['de', 'en'])
  })

  it('treats an empty string as an empty list and a missing key as the fallback', () => {
    expect(listVal({ k: '' }, 'k', ['x'])).toEqual([])
    expect(listVal({}, 'k', ['x'])).toEqual(['x'])
    expect(listVal(undefined, 'k')).toEqual([])
  })
})
