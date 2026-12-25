import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'

/**
 * A preview authorizes actions on its current scope only. React Query keeps a
 * mutation's hook-level callbacks alive after reset(). Per-call callbacks are
 * detached on reset, replacement and unmount, so an old page cannot repopulate
 * the plan after switching from a single video to the whole library.
 */
export function useRepairPreview<Page>(
  fetchPage: (offset: number) => Promise<Page>,
  appendPage: (previous: Page, page: Page) => Page,
) {
  const [preview, setPreview] = useState<Page | null>(null)
  const { mutate, reset, isPending, isError } = useMutation({ mutationFn: fetchPage })
  return {
    preview,
    isPending,
    isError,
    request(offset: number) {
      // A failed refresh must not leave the old plan actionable.
      if (offset === 0) setPreview(null)
      mutate(offset, {
        onSuccess: (page) => {
          setPreview((prev) => (prev !== null && offset > 0 ? appendPage(prev, page) : page))
        },
      })
    },
    clear() {
      reset()
      setPreview(null)
    },
  }
}
