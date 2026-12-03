import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Loader2, Search, X } from 'lucide-react'
import { ApiError, searchLibrary } from '../lib/api'
import { materialMeta } from '../lib/material'
import type { Chunk, DocumentMeta } from '../types'

interface SearchDialogProps {
  open: boolean
  documents: DocumentMeta[]
  activeDocument: DocumentMeta | null
  selectedDocumentIds: ReadonlySet<string>
  onClose: () => void
  onJump: (chunk: Chunk) => void
}

type SearchScope = 'selected' | 'active' | 'all'

function highlightTerms(text: string, query: string): ReactNode {
  const tokens = Array.from(
    new Set(
      query
        .trim()
        .split(/\s+/)
        .filter((token) => token.length >= 1)
        .slice(0, 6),
    ),
  )
  if (tokens.length === 0) {
    return text
  }
  const escaped = tokens
    .sort((a, b) => b.length - a.length)
    .map((token) => token.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const pattern = new RegExp(`(${escaped.join('|')})`, 'gi')
  const parts = text.split(pattern)
  return parts.map((part, index) =>
    index % 2 === 1 ? (
      <mark key={index} className="rounded-[2px] bg-[#FEF08A] px-0.5 text-ink">
        {part}
      </mark>
    ) : (
      part
    ),
  )
}

export function SearchDialog({
  open,
  documents,
  activeDocument,
  selectedDocumentIds,
  onClose,
  onJump,
}: SearchDialogProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState('')
  const [scope, setScope] = useState<SearchScope>('selected')
  const [results, setResults] = useState<Chunk[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [searchedQuery, setSearchedQuery] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)

  const docById = useMemo(
    () => new Map(documents.map((doc) => [doc.id, doc])),
    [documents],
  )
  const readyDocs = useMemo(
    () => documents.filter((doc) => doc.status === 'ready'),
    [documents],
  )
  const selectedReadyIds = useMemo(
    () => readyDocs.filter((doc) => selectedDocumentIds.has(doc.id)).map((doc) => doc.id),
    [readyDocs, selectedDocumentIds],
  )
  const activeReadyId =
    activeDocument && activeDocument.status === 'ready' ? activeDocument.id : null

  const effectiveDocIds = useMemo(() => {
    if (scope === 'active') {
      return activeReadyId ? [activeReadyId] : []
    }
    if (scope === 'selected') {
      return selectedReadyIds
    }
    return readyDocs.map((doc) => doc.id)
  }, [activeReadyId, readyDocs, scope, selectedReadyIds])

  useEffect(() => {
    if (!open) {
      return
    }
    if (scope === 'selected' && selectedReadyIds.length === 0 && readyDocs.length > 0) {
      setScope('all')
    }
    const timer = window.setTimeout(() => {
      inputRef.current?.focus()
      inputRef.current?.select()
    }, 10)
    return () => window.clearTimeout(timer)
  }, [open, readyDocs.length, scope, selectedReadyIds.length])

  useEffect(() => {
    if (!open) {
      return
    }
    const trimmed = query.trim()
    if (!trimmed) {
      setResults([])
      setError(null)
      setLoading(false)
      setSearchedQuery('')
      setActiveIndex(0)
      return
    }
    if (effectiveDocIds.length === 0) {
      setResults([])
      setError(null)
      setLoading(false)
      setSearchedQuery(trimmed)
      return
    }

    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      setLoading(true)
      setError(null)
      try {
        const response = await searchLibrary(trimmed, {
          docIds: effectiveDocIds,
          limit: 16,
          signal: controller.signal,
        })
        if (!controller.signal.aborted) {
          setResults(response.results)
          setSearchedQuery(response.query)
          setActiveIndex(0)
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return
        }
        setResults([])
        setError(
          caught instanceof ApiError || caught instanceof Error
            ? caught.message
            : '搜索失败，请稍后重试。',
        )
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }, 200)

    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [effectiveDocIds, open, query])

  useEffect(() => {
    if (!open) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing) {
        return
      }
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      } else if (event.key === 'ArrowDown' && results.length > 0) {
        event.preventDefault()
        setActiveIndex((current) => (current + 1) % results.length)
      } else if (event.key === 'ArrowUp' && results.length > 0) {
        event.preventDefault()
        setActiveIndex((current) => (current - 1 + results.length) % results.length)
      } else if (event.key === 'Enter' && results[activeIndex]) {
        event.preventDefault()
        onJump(results[activeIndex])
        onClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [activeIndex, onClose, onJump, open, results])

  if (!open) {
    return null
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/25 px-4 pt-[11vh] backdrop-blur-[1px]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="全文检索资料库"
        className="menu-enter flex max-h-[72vh] w-full max-w-[640px] flex-col overflow-hidden rounded-xl border border-[#DDDDD8] bg-white shadow-[0_24px_64px_rgba(20,20,20,0.18)]"
      >
        <div className="flex items-center gap-2.5 border-b border-line px-4 py-3">
          {loading ? (
            <Loader2 size={16} className="shrink-0 animate-spin text-muted" aria-hidden="true" />
          ) : (
            <Search size={16} className="shrink-0 text-muted" aria-hidden="true" />
          )}
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="在本地资料库中搜索关键词或术语…"
            aria-label="搜索关键词"
            className="min-w-0 flex-1 bg-transparent text-[14px] text-ink placeholder:text-[#9A9A95] focus:outline-none"
          />
          {query ? (
            <button
              type="button"
              onClick={() => setQuery('')}
              aria-label="清空搜索词"
              className="flex h-6 w-6 items-center justify-center rounded text-muted hover:bg-[#F4F4F1] hover:text-ink"
            >
              <X size={13} aria-hidden="true" />
            </button>
          ) : null}
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭搜索"
            className="rounded border border-line px-1.5 py-0.5 font-mono text-[10px] text-muted hover:bg-[#F5F5F2]"
          >
            Esc
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-[#FAF9F6] px-4 py-2 text-[11px]">
          <div className="flex items-center gap-1.5" role="group" aria-label="搜索范围">
            <button
              type="button"
              onClick={() => setScope('selected')}
              className={`rounded-md px-2 py-1 transition-colors ${
                scope === 'selected'
                  ? 'bg-ink text-white'
                  : 'text-[#4A4A4A] hover:bg-[#EFEFEA]'
              }`}
            >
              已勾选 ({selectedReadyIds.length})
            </button>
            <button
              type="button"
              onClick={() => setScope('active')}
              disabled={!activeReadyId}
              className={`rounded-md px-2 py-1 transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
                scope === 'active'
                  ? 'bg-ink text-white'
                  : 'text-[#4A4A4A] hover:bg-[#EFEFEA]'
              }`}
            >
              仅当前资料
            </button>
            <button
              type="button"
              onClick={() => setScope('all')}
              className={`rounded-md px-2 py-1 transition-colors ${
                scope === 'all'
                  ? 'bg-ink text-white'
                  : 'text-[#4A4A4A] hover:bg-[#EFEFEA]'
              }`}
            >
              全部就绪 ({readyDocs.length})
            </button>
          </div>
          <span className="text-[11px] text-muted">本地索引即时检索，不调用对话模型</span>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-2">
          {error ? (
            <div className="rounded-md bg-[#FFF8F8] px-3 py-4 text-center text-[12.5px] text-[#983434]">
              {error}
            </div>
          ) : !query.trim() ? (
            <div className="px-4 py-8 text-center text-[12.5px] text-muted">
              输入中文术语、英文词或概念名称，点击结果直接跳转并高亮原文。
            </div>
          ) : effectiveDocIds.length === 0 ? (
            <div className="px-4 py-8 text-center text-[12.5px] text-muted">
              当前范围内没有已解析完成的资料。
            </div>
          ) : !loading && searchedQuery && results.length === 0 ? (
            <div className="px-4 py-8 text-center text-[12.5px] text-muted">
              未找到与「{searchedQuery}」匹配的原文片段。
            </div>
          ) : (
            <ul className="space-y-1" role="listbox" aria-label="搜索结果">
              {results.map((chunk, index) => {
                const doc = docById.get(chunk.doc_id)
                const palette = materialMeta(doc?.kind ?? 'textbook')
                const isActive = index === activeIndex
                const snippet =
                  chunk.text.length > 220
                    ? `${chunk.text.slice(0, 220).trimEnd()}…`
                    : chunk.text
                return (
                  <li key={chunk.id} role="option" aria-selected={isActive}>
                    <button
                      type="button"
                      onMouseEnter={() => setActiveIndex(index)}
                      onClick={() => {
                        onJump(chunk)
                        onClose()
                      }}
                      className={`block w-full rounded-lg border px-3 py-2.5 text-left transition-colors ${
                        isActive
                          ? 'border-accent/35 bg-accent/[0.045]'
                          : 'border-transparent hover:bg-[#F7F7F4]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span
                            className="h-1.5 w-1.5 shrink-0 rounded-full"
                            style={{ backgroundColor: palette.color }}
                            aria-hidden="true"
                          />
                          <span
                            className="shrink-0 font-mono text-[9.5px]"
                            style={{ color: palette.color }}
                          >
                            {palette.shortLabel}
                          </span>
                          <span className="truncate text-[11.5px] font-medium text-ink">
                            {chunk.doc_name}
                          </span>
                        </div>
                        <span className="shrink-0 font-mono text-[10.5px] text-muted">
                          {chunk.heading
                            ? `${chunk.heading.slice(0, 18)} · 第 ${chunk.page} 节`
                            : `第 ${chunk.page} 页`}
                        </span>
                      </div>
                      <p className="mt-1.5 line-clamp-3 whitespace-pre-wrap break-words text-[12px] leading-5 text-[#43433E]">
                        {highlightTerms(snippet, searchedQuery || query)}
                      </p>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>

        {results.length > 0 ? (
          <div className="flex items-center justify-between border-t border-line bg-[#FAF9F6] px-4 py-1.5 font-mono text-[10px] text-muted">
            <span>共 {results.length} 条匹配</span>
            <span>↑↓ 选择 · Enter 跳到原文</span>
          </div>
        ) : null}
      </div>
    </div>
  )
}
