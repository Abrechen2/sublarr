/**
 * Actions per day, stacked by category. Each category keeps the colour it has
 * everywhere else (`--cat-*`), and the legend always names it.
 */
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from 'recharts'
import { CHART_TOOLTIP_WRAPPER_STYLE } from '@/lib/chartTooltip'
import { ACTION_CATEGORIES } from '@/lib/actionCategories'
import { EmptyChart } from '@/components/statistics/primitives'

const TOOLTIP_STYLE = {
  backgroundColor: 'var(--bg-surface)',
  border: '1px solid var(--border)',
  borderRadius: '8px',
  fontSize: 12,
  color: 'var(--text-primary)',
}

interface Props {
  dates: string[]
  groups: Record<string, number[]>
  labelOf: (group: string) => string
  emptyLabel: string
}

export function ActionGroupChart({ dates, groups, labelOf, emptyLabel }: Props) {
  // Fixed category order, so a colour never moves between ranges.
  const present = ACTION_CATEGORIES.filter((g) => (groups[g] ?? []).some((n) => n > 0))
  if (dates.length === 0 || present.length === 0) return <EmptyChart label={emptyLabel} />

  const rows = dates.map((date, i) => {
    const row: Record<string, string | number> = { date: date.slice(5) } // MM-DD
    for (const g of present) row[g] = groups[g]?.[i] ?? 0
    return row
  })

  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={rows} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
        <XAxis dataKey="date" stroke="var(--text-muted)" tick={{ fontSize: 11 }} minTickGap={24} />
        <YAxis stroke="var(--text-muted)" tick={{ fontSize: 11 }} allowDecimals={false} width={36} />
        <Tooltip wrapperStyle={CHART_TOOLTIP_WRAPPER_STYLE} contentStyle={TOOLTIP_STYLE} cursor={{ fill: 'var(--bg-surface-hover)' }} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        {present.map((g) => (
          <Bar key={g} dataKey={g} name={labelOf(g)} stackId="actions" fill={`var(--cat-${g})`} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  )
}
