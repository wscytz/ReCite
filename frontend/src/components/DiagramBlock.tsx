import { useEffect, useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { AlertCircle, RotateCw } from 'lucide-react'
import mermaid from 'mermaid'
import { Transformer } from 'markmap-lib'
import { Markmap } from 'markmap-view'
import { repairDiagram } from '../lib/api'
import type { ApiSettings } from '../types'

mermaid.initialize({
  startOnLoad: false,
  securityLevel: 'strict',
  theme: 'neutral',
  fontFamily: 'inherit',
})

const MERMAID_FIRST_WORDS = new Set([
  'flowchart',
  'graph',
  'sequencediagram',
  'classdiagram',
  'statediagram',
  'statediagram-v2',
  'erdiagram',
  'journey',
  'gantt',
  'pie',
  'quadrantchart',
  'requirementdiagram',
  'gitgraph',
  'c4context',
  'c4container',
  'c4component',
  'c4dynamic',
  'c4deployment',
  'mindmap',
  'timeline',
  'zenuml',
  'sankey-beta',
  'xychart-beta',
  'block-beta',
  'packet-beta',
  'architecture-beta',
  'kanban',
  'radar-beta',
  'treemap-beta',
  'info',
  'packet',
])

export function firstWordOf(source: string): string {
  const line = source
    .split('\n')
    .map((candidate) => candidate.trim())
    .find((candidate) => candidate && !candidate.startsWith('%%'))
  return (line ?? '').split(/\s+/)[0]?.toLowerCase() ?? ''
}

interface DiagramBlockProps {
  kind: 'mermaid' | 'markmap'
  source: string
  settings: ApiSettings
}

export function DiagramBlock({ kind, source, settings }: DiagramBlockProps) {
  if (kind === 'mermaid') {
    return <MermaidDiagram source={source} settings={settings} />
  }
  return <MarkmapDiagram source={source} settings={settings} />
}

function DiagramFrame({
  children,
  error,
  onRetry,
}: {
  children: ReactNode
  error?: string | null
  onRetry?: () => void
}) {
  return (
    <figure className="my-3 overflow-hidden rounded-md border border-line bg-white">
      <div className="overflow-x-auto px-3 py-3">{children}</div>
      {error ? (
        <figcaption className="flex items-start gap-2 border-t border-line bg-[#FFF8F8] px-3 py-2 text-[11.5px] leading-5 text-[#983434]">
          <AlertCircle size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span className="min-w-0 flex-1 break-words">{error}</span>
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-[#7A2E2E] hover:bg-[#F7E8E8]"
            >
              <RotateCw size={11} aria-hidden="true" />
              重试
            </button>
          ) : null}
        </figcaption>
      ) : null}
    </figure>
  )
}

function SourceFallback({ source }: { source: string }) {
  return (
    <pre className="max-h-[320px] overflow-auto rounded bg-[#F7F7F5] p-3 font-mono text-[11.5px] leading-5 text-[#3F3F3F]">
      {source}
    </pre>
  )
}

function MermaidDiagram({ source, settings }: { source: string; settings: ApiSettings }) {
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, '')
  const [svg, setSvg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const repairedRef = useRef<string | null>(null)
  const renderingRef = useRef(0)

  useEffect(() => {
    let cancelled = false
    const ticket = ++renderingRef.current

    const render = async () => {
      const firstWord = firstWordOf(source)
      let candidate = source
      let firstError: string | null = null

      if (!MERMAID_FIRST_WORDS.has(firstWord)) {
        firstError = `图表类型 “${firstWord || '(空)'}” 无法识别`
      } else {
        try {
          const result = await mermaid.render(`mmd-${id}-${attempt}`, source)
          if (!cancelled && ticket === renderingRef.current) {
            setSvg(result.svg)
            setError(null)
          }
          return
        } catch (caught) {
          firstError = caught instanceof Error ? caught.message : '图表语法错误'
        }
      }

      // One repair attempt by the light tier, then a visible fallback.
      let repairError: string | null = null
      if (!repairedRef.current) {
        const repair = await repairDiagram('mermaid', source, firstError ?? '', settings)
        repairedRef.current = repair.repaired
        repairError = repair.error
      }
      if (cancelled || ticket !== renderingRef.current) {
        return
      }
      candidate = repairedRef.current ?? source
      if (repairedRef.current) {
        try {
          const result = await mermaid.render(`mmd-${id}-${attempt}-r`, candidate)
          if (!cancelled && ticket === renderingRef.current) {
            setSvg(result.svg)
            setError(null)
            return
          }
        } catch (caught) {
          firstError = caught instanceof Error ? caught.message : firstError
        }
      }
      if (!cancelled && ticket === renderingRef.current) {
        setSvg(null)
        const suffix = repairedRef.current
          ? '（自动修复后仍无法渲染）'
          : repairError
            ? `（自动修复未成功：${repairError}）`
            : '（自动修复未成功）'
        setError(firstError ? `${firstError}${suffix}` : suffix.slice(1, -1))
      }
    }

    void render()
    return () => {
      cancelled = true
    }
  }, [attempt, id, settings, source])

  const retry = () => {
    repairedRef.current = null
    setError(null)
    setAttempt((value) => value + 1)
  }

  if (svg) {
    return (
      <DiagramFrame>
        {/* mermaid runs with securityLevel 'strict', which sanitises labels. */}
        <div className="flex justify-center [&_svg]:max-w-full" dangerouslySetInnerHTML={{ __html: svg }} />
      </DiagramFrame>
    )
  }
  return (
    <DiagramFrame error={error ?? '正在渲染图表…'} onRetry={retry}>
      <SourceFallback source={source} />
    </DiagramFrame>
  )
}

const transformer = new Transformer()
// Never render raw model HTML directly inside the main-origin SVG foreignObject.
transformer.md.set({ html: false })

function MarkmapDiagram({ source }: { source: string; settings: ApiSettings }) {
  const svgRef = useRef<SVGSVGElement>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const svg = svgRef.current
    if (!svg) {
      return
    }
    let instance: Markmap | null = null
    let cancelled = false
    let frame = 0

    // Markmap measures the SVG to fit its content. Creating it before the
    // layout exists makes that measurement zero and poisons the zoom, so wait
    // for a real size first.
    const create = () => {
      if (cancelled) {
        return
      }
      const rect = svg.getBoundingClientRect()
      if (rect.width < 8 || rect.height < 8) {
        frame = window.requestAnimationFrame(create)
        return
      }
      try {
        // d3-zoom reads the SVG's viewBox or its width/height attributes.
        // A percentage width makes that read throw, so pin a pixel viewBox.
        const width = Math.max(8, Math.round(rect.width))
        const height = Math.max(8, Math.round(rect.height))
        svg.setAttribute('viewBox', `0 0 ${width} ${height}`)
        svg.setAttribute('width', String(width))
        svg.setAttribute('height', String(height))
        const { root } = transformer.transform(source)
        instance = Markmap.create(svg, { autoFit: false, duration: 0, paddingX: 12 }, root)
        setError(null)
        frame = window.requestAnimationFrame(() => {
          if (!cancelled) {
            void instance?.fit().catch(() => undefined)
          }
        })
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : '思维导图无法解析')
      }
    }
    frame = window.requestAnimationFrame(create)

    return () => {
      cancelled = true
      window.cancelAnimationFrame(frame)
      instance?.destroy()
    }
  }, [source])

  if (error) {
    return (
      <DiagramFrame error={error}>
        <SourceFallback source={source} />
      </DiagramFrame>
    )
  }
  return (
    <DiagramFrame>
      <svg
        ref={svgRef}
        role="img"
        aria-label="思维导图"
        className="block h-[300px] w-full"
      />
    </DiagramFrame>
  )
}
