import {lazy,Suspense} from "react"
const Analysis=lazy(()=>import("./Studio/LibraryAnalysis"))
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { ToolShell } from '@/components/layout/ToolShell'
import { RepairNav } from '@/components/repair/RepairNav'
import { RepairToolPage } from '@/components/repair/RepairToolPage'
import { DEFAULT_TOOL, toolById } from '@/components/repair/repairTools'

function ToolRoute() {
  const { tool: id } = useParams()
  const { search } = useLocation()
  const tool = toolById(id)
  if (!tool) return <Navigate to={{ pathname: `/repair/${DEFAULT_TOOL}`, search }} replace />
  return <RepairToolPage key={tool.id} tool={tool} />
}

/** /repair/<tool>: the second navigation plus one tool per page; /repair opens the first. */
export function RepairPage() {
  const { search } = useLocation()
  return (
    <ToolShell testId="repair-page" nav={<RepairNav />}>
      <Routes>
        <Route index element={<Navigate to={{ pathname: DEFAULT_TOOL, search }} replace />} />
        <Route path="analysis" element={<Suspense fallback="…"><Analysis key={search}/></Suspense>} />
        <Route path=":tool" element={<ToolRoute />} />
      </Routes>
    </ToolShell>
  )
}
