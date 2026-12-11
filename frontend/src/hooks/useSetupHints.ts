import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getSetupHints, setSetupHintDismissed } from '@/api/system/setupHints'

// Under ['config'] so that saving a setting refreshes the hints with it.
const QUERY_KEY = ['config', 'setup-hints'] as const
const REFRESH_MS = 60_000
const PENDING_CHECK_MS = 3_000

export function useSetupHints() {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: QUERY_KEY,
    queryFn: getSetupHints,
    refetchInterval: (q) => (q.state.data?.checking ? PENDING_CHECK_MS : REFRESH_MS),
  })
  const mutation = useMutation({
    mutationFn: ({ id, dismissed }: { id: string; dismissed: boolean }) =>
      setSetupHintDismissed(id, dismissed),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: QUERY_KEY }),
  })
  return {
    hints: query.data?.hints ?? [],
    count: query.data?.count ?? 0,
    isLoading: query.isLoading,
    isError: query.isError,
    setDismissed: mutation.mutate,
  }
}
