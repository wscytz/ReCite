import ReactMarkdown, { type Components } from 'react-markdown'
import type { ReactNode } from 'react'
import { citationKeyFromHref, prepareMarkdown } from '../lib/markdown'
import type { Chunk, CitationMap, MaterialKind } from '../types'
import { CitationBadge } from './CitationBadge'

interface MarkdownAnswerProps {
  content: string
  citations: CitationMap
  materialKinds: Record<string, MaterialKind>
  activeChunkId: string | null
  streaming: boolean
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

export function MarkdownAnswer({
  content,
  citations,
  materialKinds,
  activeChunkId,
  streaming,
  onJump,
}: MarkdownAnswerProps) {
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
  }

  return (
    <div
      className={`md-body text-[14px] text-ink ${streaming ? 'is-streaming' : ''}`}
    >
      <ReactMarkdown components={components}>
        {prepareMarkdown(content, streaming)}
      </ReactMarkdown>
    </div>
  )
}
