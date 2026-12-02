import { Suspense, lazy, useMemo } from 'react'
import { parseDeclarative } from '../lib/declarative'
import type { CardSource } from '../types'
import { CompareTable } from './CompareTable'
import { QuizCard } from './QuizCard'

// ECharts is heavy; it is pulled in only when a chart is actually rendered.
const ChartBlock = lazy(() =>
  import('./ChartBlock').then((module) => ({ default: module.ChartBlock })),
)

interface DeclarativeBlockProps {
  kind: string
  source: string
  citationSource?: CardSource
}

export function DeclarativeBlock({
  kind,
  source,
  citationSource,
}: DeclarativeBlockProps) {
  const parsed = useMemo(
    () => parseDeclarative(kind, source),
    [kind, source],
  )

  if (!parsed.ok) {
    return (
      <div className="mb-3 overflow-hidden rounded-md border border-[#E6D8BC] bg-[#FFFBF2] last:mb-0">
        <p className="border-b border-[#E6D8BC] px-2.5 py-1.5 text-[10.5px] text-[#8A5B18]">
          组件数据未通过校验：{parsed.message}
        </p>
        <pre className="max-h-48 overflow-auto p-2.5 font-mono text-[10.5px] leading-[1.6] text-[#6F6F6A]">
          {source}
        </pre>
      </div>
    )
  }

  if (parsed.kind === 'chart') {
    return (
      <Suspense
        fallback={
          <div className="mb-3 rounded-md border border-line bg-[#FAFAF8] px-2.5 py-3 text-[11px] text-muted last:mb-0">
            正在加载统计图…
          </div>
        }
      >
        <ChartBlock spec={parsed.spec} />
      </Suspense>
    )
  }

  if (parsed.kind === 'compare') {
    return <CompareTable spec={parsed.spec} />
  }

  return <QuizCard spec={parsed.spec} source={citationSource} />
}
