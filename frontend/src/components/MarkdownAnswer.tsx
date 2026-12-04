import ReactMarkdown, { type Components } from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import { Suspense, isValidElement, lazy, useMemo } from 'react'
import type { ReactNode } from 'react'
import 'katex/dist/katex.min.css'
import { citationKeyFromHref, prepareMarkdown } from '../lib/markdown'
import type {
  ApiSettings,
  CardSource,
  Chunk,
  CitationMap,
  MaterialKind,
} from '../types'
import { CitationBadge } from './CitationBadge'

// Mermaid and Markmap are large; they load only when a diagram is rendered.
const DiagramBlock = lazy(() =>
  import('./DiagramBlock').then((module) => ({ default: module.DiagramBlock })),
)

// Interactive artifacts run inside an isolated sandbox; load the wrapper only
// when the model actually emits an ```artifact fence.
const ArtifactBlock = lazy(() =>
  import('./ArtifactBlock').then((module) => ({ default: module.ArtifactBlock })),
)

// Declarative components are validated as JSON and rendered by fixed
// components. The module (and ECharts, one level down) is lazy.
const DeclarativeBlock = lazy(() =>
  import('./DeclarativeBlock').then((module) => ({
    default: module.DeclarativeBlock,
  })),
)

/**
 * Inline-flavoured Markdown (GFM tables excluded by usage) for tight UI spots:
 * citation excerpts, caveat bullets and self-check questions. Raw HTML is
 * never rendered, and math goes through KaTeX just like answer bodies.
 */
export function InlineMarkdown({
  content,
  className,
}: {
  content: string
  className?: string
}) {
  return (
    <span className={`md-body text-[13px] leading-[1.7] text-ink ${className ?? ''}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: false }]]}
        components={{
          p({ children }) {
            return <span className="block last:inline">{children}</span>
          },
          strong({ children }) {
            return <strong className="font-semibold text-[#111]">{children}</strong>
          },
          em({ children }) {
            return <em>{children}</em>
          },
          code({ children, className: cls }) {
            return (
              <code
                className={`${cls ?? ''} rounded bg-[#EFEFEC] px-1 py-0.5 font-mono text-[0.92em] text-[#262626]`}
              >
                {children}
              </code>
            )
          },
          a({ href, children }) {
            if (href && /^https?:\/\//i.test(href)) {
              return (
                <a
                  href={href}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="text-accent underline underline-offset-2"
                >
                  {children}
                </a>
              )
            }
            return <span>{children}</span>
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </span>
  )
}

interface MarkdownAnswerProps {
  content: string
  citations: CitationMap
  materialKinds: Record<string, MaterialKind>
  activeChunkId: string | null
  streaming: boolean
  settings: ApiSettings
  onJump: (chunk: Chunk) => void
}

function plainChildText(children: ReactNode): string {
  if (typeof children === 'string' || typeof children === 'number') {
    return String(children)
  }
  if (Array.isArray(children)) {
    return children.map(plainChildText).join('')
  }
  return ''
}

function codeText(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') {
    return String(node)
  }
  if (Array.isArray(node)) {
    return node.map(codeText).join('')
  }
  if (isValidElement(node)) {
    return codeText((node.props as { children?: ReactNode }).children)
  }
  return ''
}

export function MarkdownAnswer({
  content,
  citations,
  materialKinds,
  activeChunkId,
  streaming,
  settings,
  onJump,
}: MarkdownAnswerProps) {
  const citationSource = useMemo<CardSource | undefined>(() => {
    const chunk = Object.values(citations)[0]
    if (!chunk) {
      return undefined
    }
    return {
      chunk_id: chunk.id,
      doc_id: chunk.doc_id,
      doc_name: chunk.doc_name,
      page: chunk.page,
      quote: chunk.text.slice(0, 400),
    }
  }, [citations])

  const components: Components = {
    a({ href, children }) {
      const key = citationKeyFromHref(href)
      if (key) {
        const chunk = citations[key]
        const labelText = plainChildText(children)
        const suffix = labelText.toLowerCase().startsWith(key)
          ? labelText.slice(key.length)
          : ''
        return (
          <span className="whitespace-nowrap">
            <CitationBadge
              label={key}
              chunk={chunk}
              materialKind={
                chunk ? materialKinds[chunk.doc_id] ?? 'textbook' : 'textbook'
              }
              active={Boolean(chunk && chunk.id === activeChunkId)}
              onJump={onJump}
            />
            {suffix}
          </span>
        )
      }

      if (href && /^https?:\/\//i.test(href)) {
        return (
          <a
            href={href}
            target="_blank"
            rel="noreferrer noopener"
            className="text-accent underline decoration-accent/30 underline-offset-2 hover:decoration-accent"
          >
            {children}
          </a>
        )
      }

      return <span>{children}</span>
    },
    p({ children }) {
      return <p className="mb-2.5 whitespace-pre-wrap leading-[1.75] last:mb-0">{children}</p>
    },
    ul({ children }) {
      return <ul className="mb-2.5 list-disc space-y-1 pl-5 last:mb-0">{children}</ul>
    },
    ol({ children }) {
      return <ol className="mb-2.5 list-decimal space-y-1 pl-5 last:mb-0">{children}</ol>
    },
    li({ children }) {
      return <li className="pl-0.5 leading-[1.7]">{children}</li>
    },
    h1({ children }) {
      return <h1 className="mb-2 mt-4 text-[16px] font-semibold tracking-tight first:mt-0">{children}</h1>
    },
    h2({ children }) {
      return <h2 className="mb-2 mt-4 text-[15px] font-semibold tracking-tight first:mt-0">{children}</h2>
    },
    h3({ children }) {
      return <h3 className="mb-1.5 mt-3.5 text-[14px] font-semibold tracking-tight first:mt-0">{children}</h3>
    },
    strong({ children }) {
      return <strong className="font-semibold text-[#111]">{children}</strong>
    },
    blockquote({ children }) {
      return (
        <blockquote className="my-2.5 border-l-2 border-accent/30 pl-3 text-[#4A4A4A]">
          {children}
        </blockquote>
      )
    },
    pre({ children }) {
      const first = Array.isArray(children) ? children[0] : children
      if (isValidElement(first)) {
        const className = (first.props as { className?: string }).className ?? ''
        const match =
          /language-(mermaid|markmap|artifact|chart|compare|quiz)/.exec(className)
        if (match) {
          const kind = match[1] as
            | 'mermaid'
            | 'markmap'
            | 'artifact'
            | 'chart'
            | 'compare'
            | 'quiz'
          const source = codeText((first.props as { children?: ReactNode }).children).trim()
          if (source && kind === 'artifact') {
            return (
              <Suspense
                fallback={
                  <pre className="mb-3 overflow-x-auto rounded-md border border-line bg-[#F7F7F5] p-3 font-mono text-[11.5px] text-muted last:mb-0">
                    正在加载交互沙箱…
                  </pre>
                }
              >
                <ArtifactBlock source={source} />
              </Suspense>
            )
          }
          if (source && (kind === 'chart' || kind === 'compare' || kind === 'quiz')) {
            return (
              <Suspense
                fallback={
                  <pre className="mb-3 overflow-x-auto rounded-md border border-line bg-[#F7F7F5] p-3 font-mono text-[11.5px] text-muted last:mb-0">
                    正在加载组件…
                  </pre>
                }
              >
                <DeclarativeBlock
                  kind={kind}
                  source={source}
                  citationSource={citationSource}
                />
              </Suspense>
            )
          }
          if (source) {
            return (
              <Suspense
                fallback={
                  <pre className="mb-3 overflow-x-auto rounded-md border border-line bg-[#F7F7F5] p-3 font-mono text-[11.5px] text-muted last:mb-0">
                    正在加载图表渲染器…
                  </pre>
                }
              >
                <DiagramBlock kind={kind as 'mermaid' | 'markmap'} source={source} settings={settings} />
              </Suspense>
            )
          }
        }
      }
      return (
        <pre className="mb-3 overflow-x-auto rounded-md border border-line bg-[#F7F7F5] p-3 last:mb-0">
          {children}
        </pre>
      )
    },
    code({ children, className }) {
      return (
        <code
          className={`${className ?? ''} rounded bg-[#F1F1EE] px-1 py-0.5 font-mono text-[12px] text-[#262626]`}
        >
          {children}
        </code>
      )
    },
    hr() {
      return <hr className="my-4 border-line" />
    },
    table({ children }) {
      return (
        <div className="my-3 overflow-x-auto rounded-md border border-line">
          <table className="w-full border-collapse text-left text-[12.5px] leading-[1.6]">
            {children}
          </table>
        </div>
      )
    },
    thead({ children }) {
      return <thead className="bg-[#F6F6F3] text-[#3D3D38]">{children}</thead>
    },
    th({ children }) {
      return <th className="border-b border-line px-2.5 py-1.5 font-semibold">{children}</th>
    },
    td({ children }) {
      return <td className="border-t border-line/70 px-2.5 py-1.5 align-top">{children}</td>
    },
  }

  return (
    <div
      className={`md-body text-[14px] text-ink ${streaming ? 'is-streaming' : ''}`}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: false }]]}
        components={components}
      >
        {prepareMarkdown(content, streaming)}
      </ReactMarkdown>
    </div>
  )
}
