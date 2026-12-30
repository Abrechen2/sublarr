import { expectTypeOf, it } from 'vitest'
import type { createCleanupRule, getCleanupRules } from '@/api/system/tasks'
import type { components } from '@/types/api.generated'

type Schemas = components['schemas']

it('uses the generated response for cleanup without requiring server fields on create', () => {
  type Rule = Schemas['CleanupRule']
  expectTypeOf<Awaited<ReturnType<typeof getCleanupRules>>>().toEqualTypeOf<Rule[]>()
  expectTypeOf<Rule['last_run_at']>().toEqualTypeOf<string | null>()
  expectTypeOf<Rule['config_json']>().toEqualTypeOf<Record<string, unknown>>()
  expectTypeOf<Parameters<typeof createCleanupRule>[0]>().toEqualTypeOf<
    Pick<Rule, 'name' | 'rule_type' | 'enabled' | 'schedule' | 'config_json'>
  >()
})

it('preserves optional fields with defaults and nullable values', () => {
  expectTypeOf<Schemas['SubtitleSidecar']['is_backup']>().toEqualTypeOf<boolean | undefined>()
  expectTypeOf<Schemas['SubtitleSidecar']['score']>().toEqualTypeOf<number | null | undefined>()
})
