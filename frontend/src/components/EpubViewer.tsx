import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Link, List, Loader2, RotateCw } from 'lucide-react'
import { makeBook } from 'foliate-js/view.js'
import type { FoliateBook, FoliateView } from 'foliate-js/view.js'
import { Overlayer } from 'foliate-js/overlayer.js'
import { ApiError, fetchDocumentBytes } from '../lib/api'
import { annotationToChunk } from '../lib/annotations'
import type { ParsedAnnotation } from '../lib/annotations'
import { buildReaderLink, firstChunkIdOnPage } from '../lib/deeplink'
import { materialMeta } from '../lib/material'
import { findQuoteRange } from '../lib/textQuote'
import type { QuoteAnchor } from '../lib/textQuote'
import { useDocumentAnnotations } from '../lib/useDocumentAnnotations'
import { AnnotationsPopover } from './AnnotationsPopover'
import { ObsidianExportButton } from './ObsidianExportButton'
import { DocumentLibrary } from './DocumentLibrary'
import type { Chunk, DocumentMeta, HighlightTarget, MaterialKind, TocEntry } from '../types'

interface EpubViewerProps {
  document: DocumentMeta
  documents: DocumentMeta[]
  selectedDocumentIds: ReadonlySet<string>
  busy: boolean
  highlight: HighlightTarget | null
  onSelectDocument: (docId: string) => void
  onToggleDocument: (docId: string) => void
  onRequestAdd: (kind: MaterialKind) => void
  onRequestZotero?: () => void
  onJump: (chunk: Chunk) => void
  onNotice: (message: string) => void
  onDeleteDocument: (docId: string) => void
  onReparseDocument: (docId: string) => void
}

function flattenToc(items: unknown, depth = 0): TocEntry[] {
  if (!Array.isArray(items) || depth > 4) {
    return []
  }
  const entries: TocEntry[] = []
  for (const item of items) {
    if (!item || typeof item !== 'object') {
      continue
    }
    const label = String((item as { label?: unknown }).label ?? '').trim()
    const href = String((item as { href?: unknown }).href ?? '')
    if (label) {
      entries.push({ label, href, level: String(depth + 1) })
    }
    const nested = (item as { subitems?: unknown; children?: unknown }).subitems ??
      (item as { children?: unknown }).children
    entries.push(...flattenToc(nested, depth + 1))
  }
  return entries
}

export function EpubViewer({
  document,
  documents,
  selectedDocumentIds,
  busy,
  highlight,
  onSelectDocument,
  onToggleDocument,
  onRequestAdd,
  onRequestZotero,
  onJump,
  onNotice,
  onDeleteDocument,
  onReparseDocument,
}: EpubViewerProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const tocRootRef = useRef<HTMLDivElement>(null)
  const viewRef = useRef<FoliateView | null>(null)
  const appliedAnnKeysRef = useRef<Set<string>>(new Set())
  const lastHandledJump = useRef(-1)
  const readyRef = useRef(false)
  const pendingJump = useRef<HighlightTarget | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [fraction, setFraction] = useState<number | null>(null)
  // Spine index (0-based) of the chapter in view; EPUB chunks number pages
  // from 1 in the same order, so the first chunk is `{doc}_p{index + 1}_0`.
  const [sectionIndex, setSectionIndex] = useState<number | null>(null)
  const [toc, setToc] = useState<TocEntry[]>([])
  const [tocOpen, setTocOpen] = useState(false)
  const [annotationsOpen, setAnnotationsOpen] = useState(false)
  const [relocateNonce, setRelocateNonce] = useState(0)

  const {
    annotations,
    loading: annotationsLoading,
    saveFromChunk,
    editNote,
    remove: removeAnnotation,
    addCard,
  } = useDocumentAnnotations(document, onNotice)

  useEffect(() => {
    setTocOpen(false)
    setAnnotationsOpen(false)
  }, [document.id])

  useEffect(() => {
    if (!tocOpen) {
      return
    }
    const handlePointerDown = (event: PointerEvent) => {
      if (!tocRootRef.current?.contains(event.target as Node)) {
        setTocOpen(false)
      }
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setTocOpen(false)
      }
    }
    window.document.addEventListener('pointerdown', handlePointerDown, true)
    window.document.addEventListener('keydown', handleKeyDown)
    return () => {
      window.document.removeEventListener('pointerdown', handlePointerDown, true)
      window.document.removeEventListener('keydown', handleKeyDown)
    }
  }, [tocOpen])

  useEffect(() => {
    let disposed = false
    const controller = new AbortController()
    const container = containerRef.current
    if (!container) {
      return
    }

    setLoading(true)
    setLoadError(null)
    setFraction(null)
    setToc([])
    lastHandledJump.current = -1
    readyRef.current = false
    pendingJump.current = null

    const view = window.document.createElement('foliate-view') as unknown as FoliateView
    view.style.cssText = 'display:block;width:100%;height:100%'
    container.appendChild(view)
    viewRef.current = view

    const handleRelocate = (event: Event) => {
      const detail = (event as CustomEvent<{ fraction?: number }>).detail
      if (typeof detail?.fraction === 'number' && Number.isFinite(detail.fraction)) {
        setFraction(detail.fraction)
      }
      setRelocateNonce((value) => value + 1)
    }
    view.addEventListener('relocate', handleRelocate)

    // The view re-emits relocate without the spine index, so the chapter
    // number comes straight from the paginator's own event. It exists only
    // after the book is opened.
    const handleRendererRelocate = (event: Event) => {
      const detail = (event as CustomEvent<{ index?: number }>).detail
      if (typeof detail?.index === 'number' && Number.isFinite(detail.index)) {
        setSectionIndex(detail.index)
      }
    }

    const load = async () => {
      try {
        const bytes = await fetchDocumentBytes(document.id, controller.signal)
        if (disposed) {
          return
        }
        const file = new File([bytes], document.name || 'book.epub', {
          type: 'application/epub+zip',
        })
        const book: FoliateBook = await makeBook(file)
        if (disposed) {
          return
        }
        await view.open(book)
        if (disposed) {
          return
        }
        view.renderer?.addEventListener('relocate', handleRendererRelocate)
        // foliate opens the book but renders nothing until a page is asked
        // for; the reference reader calls renderer.next() at this point.
        try {
          await view.goToTextStart()
        } catch {
          await view.renderer?.next?.()
        }
        if (disposed) {
          return
        }
        setToc(flattenToc(book.toc))
        readyRef.current = true
        setLoading(false)
        if (pendingJump.current) {
          const target = pendingJump.current
          pendingJump.current = null
          lastHandledJump.current = target.nonce
          if (target.chunk.cfi && target.chunk.doc_id === document.id) {
            void jumpToCfiRef.current(target.chunk.cfi, { exact: target.chunk.text }, target.kind)
          }
        }
      } catch (error) {
        if (disposed || controller.signal.aborted) {
          return
        }
        setLoadError(
          error instanceof ApiError || error instanceof Error
            ? error.message
            : '无法打开这本 EPUB。',
        )
        setLoading(false)
      }
    }

    void load()

    return () => {
      disposed = true
      controller.abort()
      view.removeEventListener('relocate', handleRelocate)
      view.renderer?.removeEventListener('relocate', handleRendererRelocate)
      try {
        view.close()
      } catch {
        // The view may not have opened; nothing to close.
      }
      view.remove()
      viewRef.current = null
    }
  }, [document.id, document.name, reloadKey])

  const jumpToCfi = useCallback(
    async (cfi: string, fallbackQuote?: QuoteAnchor, kind?: MaterialKind) => {
      const view = viewRef.current
      if (!view || !readyRef.current) {
        return
      }
      let resolved
      try {
        resolved = view.resolveNavigation(cfi)
      } catch {
        resolved = undefined
      }
      if (resolved) {
        try {
          await view.goTo(cfi)
        } catch {
          // Fall through to quote matching if the chapter is already open.
        }
      }
      const contents = view.renderer?.getContents?.() ?? []
      const target = resolved
        ? contents.find((content) => content.index === resolved.index && content.overlayer)
        : contents.find((content) => content.overlayer)
      if (!target || !target.overlayer) {
        if (!resolved) {
          onNotice('这条引用的位置无法在电子书中定位。')
        }
        return
      }

      let range: Range | null = null
      if (resolved) {
        try {
          range = resolved.anchor?.(target.doc) ?? null
        } catch {
          range = null
        }
      }
      if (!range && fallbackQuote?.exact) {
        range = findQuoteRange(target.doc, fallbackQuote)
      }
      if (!range) {
        onNotice(
          resolved
            ? '这条引用的原文位置可能已变化，已定位到所在章节。'
            : '这条引用的位置无法在电子书中定位。',
        )
        return
      }
      try {
        const color = materialMeta(kind ?? document.kind).color
        target.overlayer.add(cfi, range, Overlayer.highlight, { color })
        window.setTimeout(() => target.overlayer?.remove(cfi), 1800)
      } catch {
        onNotice('这条引用的原文位置可能已变化，已定位到所在章节。')
      }
    },
    [document.kind, onNotice],
  )

  // The highlight effect is declared after jumpToCfi; the load effect above
  // runs first and reads this ref, so a jump requested while the book is
  // still opening is replayed once it is ready.
  const jumpToCfiRef = useRef(jumpToCfi)
  jumpToCfiRef.current = jumpToCfi

  useEffect(() => {
    if (!highlight || highlight.chunk.doc_id !== document.id || !highlight.chunk.cfi) {
      return
    }
    if (lastHandledJump.current === highlight.nonce) {
      return
    }
    if (!readyRef.current) {
      pendingJump.current = highlight
      return
    }
    lastHandledJump.current = highlight.nonce
    const matchingAnnotation = highlight.chunk.id.startsWith('ann_')
      ? annotations.find((item) => `ann_${item.storageId}` === highlight.chunk.id)
      : undefined
    const anchor: QuoteAnchor = matchingAnnotation
      ? {
          exact: matchingAnnotation.quote,
          prefix: matchingAnnotation.prefix,
          suffix: matchingAnnotation.suffix,
        }
      : { exact: highlight.chunk.text }
    void jumpToCfi(highlight.chunk.cfi, anchor, highlight.kind)
  }, [annotations, document.id, highlight, jumpToCfi])

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) {
        return
      }
      const target = event.target
      if (
        target instanceof HTMLElement &&
        target.closest('input, textarea, select, [contenteditable="true"], [role="dialog"]')
      ) {
        return
      }
      const view = viewRef.current
      if (!view || loading) {
        return
      }
      if (event.key === 'ArrowRight' || event.key === 'PageDown') {
        event.preventDefault()
        void view.goRight()
      } else if (event.key === 'ArrowLeft' || event.key === 'PageUp') {
        event.preventDefault()
        void view.goLeft()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [loading])

  useEffect(() => {
    const view = viewRef.current
    if (!view || !readyRef.current || loading) {
      return
    }
    const contents = view.renderer?.getContents?.() ?? []
    for (const content of contents) {
      if (!content.overlayer) {
        continue
      }
      for (const oldKey of appliedAnnKeysRef.current) {
        try {
          content.overlayer.remove(oldKey)
        } catch {
          // Ignore keys not present in this chapter.
        }
      }
    }
    const nextKeys = new Set<string>()
    for (const item of annotations) {
      if (!item.cfi) {
        continue
      }
      try {
        const resolved = view.resolveNavigation(item.cfi)
        if (!resolved) {
          continue
        }
        const target = contents.find(
          (content) => content.index === resolved.index && content.overlayer,
        )
        if (!target || !target.overlayer) {
          continue
        }
        let range: Range | null = null
        try {
          range = resolved.anchor?.(target.doc) ?? null
        } catch {
          range = null
        }
        if (!range && item.quote) {
          range = findQuoteRange(target.doc, {
            exact: item.quote,
            prefix: item.prefix,
            suffix: item.suffix,
          })
        }
        if (!range) {
          continue
        }
        const key = `ann-${item.storageId}`
        target.overlayer.add(key, range, Overlayer.highlight, { color: '#FACC15' })
        nextKeys.add(key)
      } catch {
        // An annotation whose CFI no longer matches skips silently.
      }
    }
    appliedAnnKeysRef.current = nextKeys
  }, [annotations, loading, relocateNonce])

  const handleJumpAnnotation = useCallback(
    (parsed: ParsedAnnotation) => {
      const chunk = annotationToChunk(parsed, document)
      if (chunk) {
        onJump(chunk)
      } else if (parsed.cfi) {
        void jumpToCfi(parsed.cfi)
      }
    },
    [document, jumpToCfi, onJump],
  )

  const progress = useMemo(() => {
    if (fraction === null) {
      return 'EPUB'
    }
    return `${Math.min(100, Math.max(0, Math.round(fraction * 100)))}%`
  }, [fraction])

  const copySectionLink = async () => {
    // Same shape as the reader_url the MCP server hands out for PDFs; the
    // section's first chunk carries the CFI that reopens this place.
    const page = sectionIndex === null ? null : sectionIndex + 1
    const url = buildReaderLink(
      {
        docId: document.id,
        chunkId: page ? firstChunkIdOnPage(document.id, page) : null,
        page,
      },
      window.location.origin,
    )
    try {
      await navigator.clipboard.writeText(url)
      onNotice(page ? `已复制指向第 ${page} 章的链接。` : '已复制本书链接。')
    } catch {
      onNotice('复制失败：浏览器没有允许访问剪贴板。')
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-11 shrink-0 items-center justify-between gap-3 border-b border-line bg-white pl-3.5 pr-2.5">
        <div className="flex min-w-0 flex-1 items-center">
          <DocumentLibrary
            activeDocument={document}
            documents={documents}
            selectedDocumentIds={selectedDocumentIds}
            busy={busy}
            onSelectDocument={onSelectDocument}
            onToggleDocument={onToggleDocument}
            onRequestAdd={onRequestAdd}
            onRequestZotero={onRequestZotero}
            onDeleteDocument={onDeleteDocument}
            onReparseDocument={onReparseDocument}
          />
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <span className="min-w-[52px] text-right font-mono text-[11px] tabular-nums text-muted">
            {progress}
          </span>

          <button
            type="button"
            onClick={() => void copySectionLink()}
            disabled={loading}
            aria-label={
              sectionIndex === null
                ? '复制本书链接'
                : `复制指向第 ${sectionIndex + 1} 章的链接`
            }
            title="复制当前位置的链接（可粘贴到笔记或对话里直达本章）"
            className="flex h-7 w-7 items-center justify-center rounded-md text-[#4A4A4A] transition-colors hover:bg-[#F5F5F2] hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Link size={13} strokeWidth={1.9} aria-hidden="true" />
          </button>

          <AnnotationsPopover
            document={document}
            annotations={annotations}
            loading={annotationsLoading}
            open={annotationsOpen}
            activeHighlight={highlight}
            onOpenChange={setAnnotationsOpen}
            onJumpAnnotation={handleJumpAnnotation}
            onSaveHighlight={saveFromChunk}
            onUpdateNote={editNote}
            onDeleteAnnotation={removeAnnotation}
            onAddCard={addCard}
          />

          <ObsidianExportButton docId={document.id} onNotice={onNotice} />

          <div ref={tocRootRef} className="relative">
            <button
              type="button"
              onClick={() => setTocOpen((value) => !value)}
              disabled={loading || toc.length === 0}
              aria-haspopup="dialog"
              aria-expanded={tocOpen}
              title="目录"
              className="flex h-7 items-center gap-1.5 rounded-md border border-line bg-white px-2 text-[10px] text-[#4A4A4A] transition-colors hover:border-[#CFCFCB] hover:bg-[#F9F9F7] disabled:cursor-not-allowed disabled:opacity-40"
            >
              <List size={12} strokeWidth={1.9} aria-hidden="true" />
              目录
            </button>
            {tocOpen && toc.length > 0 ? (
              <div
                role="dialog"
                aria-label="目录"
                className="menu-enter absolute right-0 top-[calc(100%+7px)] z-50 max-h-[420px] w-[300px] overflow-y-auto rounded-lg border border-[#DDDDD8] bg-white p-2 shadow-[0_18px_54px_rgba(20,20,20,0.16)]"
              >
                {toc.map((entry, index) => (
                  <button
                    key={`${entry.href}-${index}`}
                    type="button"
                    onClick={() => {
                      setTocOpen(false)
                      if (entry.href) {
                        void viewRef.current?.goTo(entry.href)
                      }
                    }}
                    className="block w-full truncate rounded px-2 py-1.5 text-left text-[11.5px] text-[#454540] hover:bg-[#F5F5F2]"
                    style={{ paddingLeft: `${8 + (Number(entry.level) - 1) * 14}px` }}
                    title={entry.label}
                  >
                    {entry.label}
                  </button>
                ))}
              </div>
            ) : null}
          </div>

          <div className="flex h-7 items-center rounded-md border border-line bg-white">
            <button
              type="button"
              onClick={() => void viewRef.current?.goLeft()}
              disabled={loading}
              aria-label="上一页"
              className="flex h-full w-7 items-center justify-center text-[#4A4A4A] transition-colors hover:bg-[#F5F5F2] disabled:cursor-not-allowed disabled:opacity-35"
            >
              <ChevronLeft size={13} aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => void viewRef.current?.goRight()}
              disabled={loading}
              aria-label="下一页"
              className="flex h-full w-7 items-center justify-center text-[#4A4A4A] transition-colors hover:bg-[#F5F5F2] disabled:cursor-not-allowed disabled:opacity-35"
            >
              <ChevronRight size={13} aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      <div className="relative min-h-0 flex-1 bg-[#F2F2EF]">
        {loading && !loadError ? (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3">
            <Loader2 size={20} className="animate-spin text-[#8B8B86]" aria-hidden="true" />
            <span className="text-[12px] text-muted">正在打开 EPUB…</span>
          </div>
        ) : null}

        {loadError ? (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-[#F2F2EF] px-6 text-center">
            <p className="max-w-[420px] text-[13px] leading-5 text-[#9B2C2C]">{loadError}</p>
            <button
              type="button"
              onClick={() => setReloadKey((value) => value + 1)}
              className="mt-4 inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-white px-3 text-[12px] text-[#3D3D3D] transition-colors hover:border-[#CFCFCB]"
            >
              <RotateCw size={13} aria-hidden="true" />
              重试
            </button>
          </div>
        ) : null}

        <div
          ref={containerRef}
          role="region"
          aria-label="EPUB 正文"
          className="h-full w-full"
        />
      </div>
    </div>
  )
}
