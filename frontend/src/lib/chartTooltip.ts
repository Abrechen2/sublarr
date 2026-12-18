import type { CSSProperties } from 'react'

/**
 * wrapperStyle for every recharts <Tooltip>. The chart's <Legend> is painted
 * after the chart body, so without a z-index a tall tooltip sits under the
 * legend text and reads as see-through.
 */
export const CHART_TOOLTIP_WRAPPER_STYLE: CSSProperties = { zIndex: 50 }
