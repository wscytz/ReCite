import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import {
  AlertTriangle,
  BookmarkPlus,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  GraduationCap,
  HelpCircle,
  Lightbulb,
  Link as LinkIcon,
  List,
  Loader2,
  MessageSquare,
  Pin,
  RotateCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import 'katex/dist/katex.min.css'
import {
  ApiError,
  createCard,
  explainPassage,
  fetchMarkdownDocument,
} from '../lib/api'
import {
  annotationToChunk,
  buildMarkdownAnnotationPayload,
} from '../lib/annotations'
import type { ParsedAnnotation } from '../lib/annotations'
import { copyText } from '../lib/clipboard'
import { buildReaderLink } from '../lib/deeplink'
import {
  EXPLAIN_MODE_META,
  VERDICT_META,
  buildCardFromMarginNote,
  buildFollowUpPrompt,
  collectSectionSubtree,
  formatMarginNoteForPin,
} from '../lib/markdownDoc'
import { materialMeta } from '../lib/material'
import { useDocumentAnnotations } from '../lib/useDocumentAnnotations'
import type {
  ApiSettings,
  ChatMode,
  Chunk,
  DocumentMeta,
  ExplainMode,
  ExplainResponse,
  HighlightTarget,
  MarkdownSection,
  MaterialKind,
} from '../types'
import { AnnotationsPopover } from './AnnotationsPopover'
import { DocumentLibrary } from './DocumentLibrary'
import { InlineMarkdown, MarkdownAnswer } from './MarkdownAnswer'
import { ObsidianExportButton } from './ObsidianExportButton'

interface MarkdownViewerProps {
  document: DocumentMeta
  documents: DocumentMeta[]
  selectedDocumentIds: ReadonlySet<string>
  busy: boolean
  highlight: HighlightTarget | null
  settings: ApiSettings
  onSelectDocument: (docId: string) => void
  onToggleDocument: (docId: string) => void
  onRequestAdd: (kind: MaterialKind) => void
  onRequestZotero?: () => void
  onJump: (chunk: Chunk) => void
  onNotice: (message: string) => void
  onDeleteDocument: (docId: string) => void
  onReparseDocument: (docId: string) => void
  onSendToChat: (prompt: { text: string; mode?: ChatMode }) => void
}

interface MarginNoteDraft {
  section: number
  heading: string
  lineStart: number
  lineEnd: number
  quote: string
  sectionText: string
  mode: ExplainMode
  userNote: string
  loading: boolean
  error: string | null
  result: ExplainResponse | null
  revealedLayers: number
  pinned: boolean
  cardAdded: boolean
}

interface SelectionPopover {
  section: number
  text: string
  x: number
  y: number
}

function CodeBlockWithCopy({ children }: { children: React.ReactNode }) {
  const preRef = useRef<HTMLPreElement>(null)
  const [copied, setCopied] = useState(false)

  const handleCopy = async () => {
    const text = preRef.current?.textContent ?? ''
    if (!text) {
      return
    }
    const ok = await copyText(text)
    if (ok) {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    }
  }

  return (
    <div className="group/code relative my-3">
      <pre
        ref={preRef}
        className="overflow-x-auto rounded-md border border-line bg-[#F6F6F3] px-3.5 py-3 font-mono text-[12px] leading-[1.6] text-[#262624]"
      >
        {children}
      </pre>
      <button
        type="button"
        onClick={() => void handleCopy()}
        title="复制代码"
        className="absolute right-2 top-2 inline-flex h-6 items-center gap-1 rounded border border-line bg-white/95 px-1.5 text-[10px] text-[#5B5B56] opacity-0 transition-opacity hover:border-[#CFCFCB] hover:text-ink group-hover/code:opacity-100 focus:opacity-100"
      >
        {copied ? <Check size={11} aria-hidden="true" /> : <Copy size={11} aria-hidden="true" />}
        {copied ? '已复制' : '复制'}
      </button>
    </div>
  )
}

const MD_COMPONENTS: Components = {
  h1({ children }) {
    return (
      <h1 className="mb-3 mt-1 text-[21px] font-semibold leading-[1.35] tracking-[-0.02em] text-ink">
        {children}
      </h1>
    )
  },
  h2({ children }) {
    return (
      <h2 className="mb-2.5 mt-1 border-b border-line/80 pb-1.5 text-[17px] font-semibold leading-[1.4] tracking-[-0.015em] text-ink">
        {children}
      </h2>
    )
  },
  h3({ children }) {
    return (
      <h3 className="mb-2 mt-1 text-[14.5px] font-semibold leading-[1.45] text-[#222]">
        {children}
      </h3>
    )
  },
  h4({ children }) {
    return (
      <h4 className="mb-1.5 mt-1 text-[13.5px] font-semibold leading-[1.5] text-[#353530]">
        {children}
      </h4>
    )
  },
  p({ children }) {
    return <p className="mb-2.5 text-[14px] leading-[1.8] text-[#262624] last:mb-0">{children}</p>
  },
  ul({ children }) {
    return (
      <ul className="mb-2.5 list-disc space-y-1.5 pl-5 text-[14px] leading-[1.75] text-[#262624] last:mb-0">
        {children}
      </ul>
    )
  },
  ol({ children }) {
    return (
      <ol className="mb-2.5 list-decimal space-y-1.5 pl-5 text-[14px] leading-[1.75] text-[#262624] last:mb-0">
        {children}
      </ol>
    )
  },
  li({ children }) {
    return <li className="pl-0.5">{children}</li>
  },
  strong({ children }) {
    return <strong className="font-semibold text-[#111]">{children}</strong>
  },
  blockquote({ children }) {
    return (
      <blockquote className="my-3 rounded-r-md border-l-[3px] border-accent/45 bg-[#FAFAF8] px-3.5 py-2.5 text-[13.5px] leading-[1.75] text-[#454540]">
        {children}
      </blockquote>
    )
  },
  hr() {
    return <hr className="my-4 border-line/90" />
  },
  pre({ children }) {
    return <CodeBlockWithCopy>{children}</CodeBlockWithCopy>
  },
  code({ children, className }) {
    if (className?.includes('language-')) {
      return <code className={`${className} font-mono text-[12px]`}>{children}</code>
    }
    return (
      <code className="rounded bg-[#EFEFEC] px-1.5 py-0.5 font-mono text-[12.5px] text-[#262624]">
        {children}
      </code>
    )
  },
  table({ children }) {
    return (
      <div className="my-3 overflow-x-auto rounded-md border border-line bg-white">
        <table className="w-full border-collapse text-left text-[12.5px] leading-[1.65]">
          {children}
        </table>
      </div>
    )
  },
  thead({ children }) {
    return <thead className="bg-[#F6F6F3] text-[#353530]">{children}</thead>
  },
  tbody({ children }) {
    return <tbody className="divide-y divide-line/70">{children}</tbody>
  },
  tr({ children }) {
    return <tr className="transition-colors hover:bg-[#FAFAF7]">{children}</tr>
  },
  th({ children }) {
    return (
      <th className="whitespace-nowrap border-b border-line px-3 py-2 text-[12px] font-semibold">
        {children}
      </th>
    )
  },
  td({ children }) {
    return <td className="px-3 py-2 align-top text-[#2A2A27]">{children}</td>
  },
  a({ href, children }) {
    if (href && /^https?:\/\//i.test(href)) {
      return (
        <a
          href={href}
          target="_blank"
          rel="noreferrer noopener"
          className="text-accent underline decoration-accent/35 underline-offset-2 hover:decoration-accent"
        >
          {children}
        </a>
      )
    }
    return <span className="text-accent">{children}</span>
  },
}

export function MarkdownViewer({
  document,
  documents,
  selectedDocumentIds,
  busy,
  highlight,
  settings,
  onSelectDocument,
  onToggleDocument,
  onRequestAdd,
  onRequestZotero,
  onJump,
  onNotice,
  onDeleteDocument,
  onReparseDocument,
  onSendToChat,
}: MarkdownViewerProps) {
  const [sections, setSections] = useState<MarkdownSection[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [tocOpen, setTocOpen] = useState(false)
  const [annotationsOpen, setAnnotationsOpen] = useState(false)
  const [activeSection, setActiveSection] = useState(1)
  const [flashSection, setFlashSection] = useState<number | null>(null)
  const [drafts, setDrafts] = useState<Record<number, MarginNoteDraft>>({})
  const [expandedPins, setExpandedPins] = useState<Record<string, boolean>>({})
  const [selectionPopover, setSelectionPopover] = useState<SelectionPopover | null>(null)

  const scrollerRef = useRef<HTMLDivElement>(null)
  const articleRef = useRef<HTMLDivElement>(null)
  const toolbarRef = useRef<HTMLDivElement>(null)
  const tocRootRef = useRef<HTMLDivElement>(null)
  const sectionRefs = useRef<Map<number, HTMLElement>>(new Map())
  const lastHandledJump = useRef(-1)
  const explainControllersRef = useRef<Map<number, AbortController>>(new Map())

  const {
    annotations,
    loading: annotationsLoading,
    savePayload,
    saveFromChunk,
    editNote,
    remove: removeAnnotation,
    addCard,
  } = useDocumentAnnotations(document, onNotice)

  const materialKinds = useMemo(() => {
    const map: Record<string, MaterialKind> = {}
    for (const item of documents) {
      map[item.id] = item.kind
    }
    return map
  }, [documents])

  const compareDocIds = useMemo(
    () =>
      documents
        .filter(
          (item) =>
            item.id !== document.id &&
            item.status === 'ready' &&
            selectedDocumentIds.has(item.id),
        )
        .map((item) => item.id),
    [document.id, documents, selectedDocumentIds],
  )

  const annotationsBySection = useMemo(() => {
    const grouped = new Map<number, ParsedAnnotation[]>()
    for (const item of annotations) {
      const key = item.page ?? 1
      const list = grouped.get(key) ?? []
      list.push(item)
      grouped.set(key, list)
    }
    return grouped
  }, [annotations])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setLoadError(null)
    setSections([])
    setDrafts({})
    setExpandedPins({})
    setSelectionPopover(null)
    setActiveSection(1)
    setTocOpen(false)
    setAnnotationsOpen(false)
    for (const pending of explainControllersRef.current.values()) {
      pending.abort()
    }
    explainControllersRef.current.clear()

    fetchMarkdownDocument(document.id, controller.signal)
      .then((payload) => {
        if (!controller.signal.aborted) {
          setSections(payload.sections)
        }
      })
      .catch((error) => {
        if (controller.signal.aborted) {
          return
        }
        setLoadError(
          error instanceof ApiError || error instanceof Error
            ? error.message
            : '无法加载这份 Markdown 文档。',
        )
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      })

    return () => {
      controller.abort()
    }
  }, [document.id, document.status, reloadKey])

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

  // Keep the floating selection toolbar inside the reader column instead of
  // letting a selection near the edge push it off-screen.
  useLayoutEffect(() => {
    const toolbar = toolbarRef.current
    if (!toolbar || !selectionPopover) {
      return
    }
    const bounds = scrollerRef.current?.getBoundingClientRect()
    const half = toolbar.offsetWidth / 2
    const minCenter = (bounds?.left ?? 0) + half + 12
    const maxCenter = Math.max(minCenter, (bounds?.right ?? window.innerWidth) - half - 12)
    const center = Math.min(Math.max(selectionPopover.x, minCenter), maxCenter)
    toolbar.style.left = `${center}px`
  }, [selectionPopover])

  const scrollToSection = useCallback((sectionNumber: number, flash = false) => {
    setActiveSection(sectionNumber)
    const element = sectionRefs.current.get(sectionNumber)
    if (element) {
      element.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
    if (flash) {
      setFlashSection(sectionNumber)
      window.setTimeout(() => {
        setFlashSection((current) => (current === sectionNumber ? null : current))
      }, 1800)
    }
  }, [])

  // Handle citation jumps & deep links pointing into this Markdown document.
  useEffect(() => {
    if (!highlight || highlight.chunk.doc_id !== document.id || sections.length === 0) {
      return
    }
    if (lastHandledJump.current === highlight.nonce) {
      return
    }
    lastHandledJump.current = highlight.nonce
    const targetSection = Math.max(1, Math.min(sections.length, highlight.chunk.page || 1))
    scrollToSection(targetSection, true)
  }, [document.id, highlight, scrollToSection, sections.length])

  // Text selection listener for floating margin-note toolbar (table rows, quotes, lines).
  useEffect(() => {
    const updateSelection = () => {
      const sel = window.getSelection()
      if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
        setSelectionPopover(null)
        return
      }
      const text = sel.toString().trim()
      if (text.length < 2 || text.length > 3000) {
        setSelectionPopover(null)
        return
      }
      const article = articleRef.current
      if (!article) {
        return
      }
      const range = sel.getRangeAt(0)
      const anchorNode = range.commonAncestorContainer
      const anchorEl =
        anchorNode instanceof HTMLElement ? anchorNode : anchorNode.parentElement
      if (!anchorEl || !article.contains(anchorEl)) {
        setSelectionPopover(null)
        return
      }
      // Ignore selections inside margin-note cards or inputs.
      if (anchorEl.closest('[data-margin-note="true"], input, textarea, button')) {
        setSelectionPopover(null)
        return
      }
      const sectionEl = anchorEl.closest<HTMLElement>('[data-section]')
      if (!sectionEl) {
        setSelectionPopover(null)
        return
      }
      const sectionNum = Number(sectionEl.dataset.section)
      if (!Number.isFinite(sectionNum) || sectionNum < 1) {
        setSelectionPopover(null)
        return
      }
      const rect = range.getBoundingClientRect()
      if (rect.width === 0 && rect.height === 0) {
        setSelectionPopover(null)
        return
      }
      setSelectionPopover({
        section: sectionNum,
        text,
        x: rect.left + rect.width / 2,
        y: Math.min(Math.max(56, rect.top - 10), window.innerHeight - 16),
      })
    }

    const handleMouseUp = () => window.setTimeout(updateSelection, 10)
    const handleKeyUp = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setSelectionPopover(null)
        return
      }
      if (event.shiftKey) {
        window.setTimeout(updateSelection, 10)
      }
    }
    const handleScroll = () => setSelectionPopover(null)

    window.document.addEventListener('mouseup', handleMouseUp)
    window.document.addEventListener('keyup', handleKeyUp)
    const scroller = scrollerRef.current
    scroller?.addEventListener('scroll', handleScroll, { passive: true })
    return () => {
      window.document.removeEventListener('mouseup', handleMouseUp)
      window.document.removeEventListener('keyup', handleKeyUp)
      scroller?.removeEventListener('scroll', handleScroll)
    }
  }, [])

  const runExplain = useCallback(
    async (input: {
      section: number
      mode: ExplainMode
      quoteOverride?: string
      userNote?: string
    }) => {
      const sec = sections.find((item) => item.section === input.section)
      if (!sec) {
        return
      }
      const subtree = collectSectionSubtree(sections, sec.section)
      const sectionMarkdown = subtree?.markdown ?? sec.markdown
      const quote = (input.quoteOverride ?? sectionMarkdown).trim().slice(0, 6000)
      const lineStart = subtree?.lineStart ?? sec.line_start
      const lineEnd = subtree?.lineEnd ?? sec.line_end
      const userNote = input.userNote ?? ''

      const existingController = explainControllersRef.current.get(sec.section)
      existingController?.abort()
      const controller = new AbortController()
      explainControllersRef.current.set(sec.section, controller)

      setSelectionPopover(null)
      window.getSelection()?.removeAllRanges()
      setActiveSection(sec.section)

      setDrafts((current) => ({
        ...current,
        [sec.section]: {
          section: sec.section,
          heading: sec.breadcrumb,
          lineStart,
          lineEnd,
          quote,
          sectionText: sectionMarkdown,
          mode: input.mode,
          userNote,
          loading: true,
          error: null,
          result: current[sec.section]?.result ?? null,
          revealedLayers: 1,
          pinned: false,
          cardAdded: false,
        },
      }))

      try {
        const result = await explainPassage(
          {
            doc_id: document.id,
            section: sec.section,
            quote,
            section_text: sectionMarkdown,
            heading: sec.breadcrumb,
            mode: input.mode,
            user_note: userNote,
            compare_doc_ids: compareDocIds,
          },
          settings,
          controller.signal,
        )
        if (controller.signal.aborted) {
          return
        }
        setDrafts((current) => {
          const prev = current[sec.section]
          if (!prev) {
            return current
          }
          return {
            ...current,
            [sec.section]: {
              ...prev,
              loading: false,
              error: null,
              result,
              revealedLayers: 1,
              pinned: false,
              cardAdded: false,
            },
          }
        })
      } catch (error) {
        if (controller.signal.aborted) {
          return
        }
        const message =
          error instanceof Error && error.message ? error.message : '生成伴读解释失败。'
        setDrafts((current) => {
          const prev = current[sec.section]
          if (!prev) {
            return current
          }
          return {
            ...current,
            [sec.section]: {
              ...prev,
              loading: false,
              error: message,
            },
          }
        })
      }
    },
    [compareDocIds, document.id, sections, settings],
  )

  const handlePinMarginNote = async (draft: MarginNoteDraft) => {
    if (!draft.result) {
      return
    }
    const noteBody = formatMarginNoteForPin(draft.result, draft.revealedLayers)
    const payload = buildMarkdownAnnotationPayload({
      docId: document.id,
      section: draft.section,
      lineStart: draft.lineStart,
      lineEnd: draft.lineEnd,
      quote: draft.quote.slice(0, 600),
      note: noteBody,
      motivation: 'note-taking',
    })
    const saved = await savePayload(payload)
    if (saved) {
      setDrafts((current) => {
        const prev = current[draft.section]
        if (!prev) {
          return current
        }
        return { ...current, [draft.section]: { ...prev, pinned: true } }
      })
      setExpandedPins((current) => ({ ...current, [saved.storageId]: true }))
      onNotice('已钉为本节伴读边注，下次打开仍会保留。')
    }
  }

  const handleSaveCardFromDraft = async (draft: MarginNoteDraft) => {
    if (!draft.result) {
      return
    }
    try {
      const card = buildCardFromMarginNote({
        doc: document,
        section: draft.section,
        heading: draft.heading,
        quote: draft.quote,
        result: draft.result,
        revealedLayers: draft.revealedLayers,
      })
      await createCard({
        front: card.front,
        back: card.back,
        source: card.source,
        status: 'pending',
      })
      window.dispatchEvent(new Event('review-cards-changed'))
      setDrafts((current) => {
        const prev = current[draft.section]
        if (!prev) {
          return current
        }
        return { ...current, [draft.section]: { ...prev, cardAdded: true } }
      })
      onNotice('已加入待审复习收件箱。')
    } catch (error) {
      onNotice(error instanceof Error && error.message ? error.message : '加入复习卡失败。')
    }
  }

  const handleQuickHighlightSelection = async () => {
    if (!selectionPopover) {
      return
    }
    const sec = sections.find((item) => item.section === selectionPopover.section)
    const payload = buildMarkdownAnnotationPayload({
      docId: document.id,
      section: selectionPopover.section,
      lineStart: sec?.line_start,
      lineEnd: sec?.line_end,
      quote: selectionPopover.text,
      motivation: 'highlighting',
    })
    const saved = await savePayload(payload)
    setSelectionPopover(null)
    window.getSelection()?.removeAllRanges()
    if (saved) {
      onNotice('已保存高亮标注。')
    }
  }

  const handleJumpAnnotation = useCallback(
    (annotation: ParsedAnnotation) => {
      const chunk = annotationToChunk(annotation, document)
      if (!chunk) {
        onNotice('这条标注缺少可定位的小节信息。')
        return
      }
      setAnnotationsOpen(false)
      setExpandedPins((current) => ({ ...current, [annotation.storageId]: true }))
      onJump(chunk)
    },
    [document, onJump, onNotice],
  )

  const handleCopySectionLink = useCallback(async () => {
    const sec = sections.find((item) => item.section === activeSection) ?? sections[0]
    const link = buildReaderLink(
      {
        docId: document.id,
        chunkId: sec?.first_chunk_id ?? undefined,
        page: sec?.section ?? 1,
      },
      window.location.origin,
    )
    const ok = await copyText(link)
    onNotice(
      ok
        ? `已复制第 ${sec?.section ?? 1} 节的原文链接。`
        : '无法写入剪贴板，请检查浏览器权限。',
    )
  }, [activeSection, document.id, onNotice, sections])

  const tocSections = useMemo(
    () => sections.filter((item) => item.level > 0),
    [sections],
  )

  const docPalette = materialMeta(document.kind)
  const isAiNote = document.external_source?.provider === 'ai_note'

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#F2F2EF]">
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-line bg-white px-3">
        <div className="flex min-w-0 items-center gap-2">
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
          {isAiNote ? (
            <span
              className="hidden shrink-0 items-center gap-1 rounded border border-[#E5D7F5] bg-[#F8F3FD] px-1.5 py-0.5 text-[10px] font-medium text-[#6B3FA0] sm:inline-flex"
              title="这份 Markdown 由 AI 整理入库；点各小节的「核查」可对照原书校验"
            >
              <Sparkles size={10} aria-hidden="true" />
              AI 笔记
            </span>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {sections.length > 0 ? (
            <span className="hidden font-mono text-[10px] tabular-nums text-[#7C7C77] md:inline">
              {activeSection}/{sections.length} 节
            </span>
          ) : null}

          <button
            type="button"
            onClick={() => void handleCopySectionLink()}
            disabled={loading || sections.length === 0}
            title="复制当前小节深链接"
            className="flex h-7 items-center gap-1 rounded-md border border-line bg-white px-2 text-[10px] text-[#4A4A4A] transition-colors hover:border-[#CFCFCB] hover:bg-[#F9F9F7] disabled:cursor-not-allowed disabled:opacity-40"
          >
            <LinkIcon size={11.5} strokeWidth={1.9} aria-hidden="true" />
            <span className="hidden sm:inline">链接</span>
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
              disabled={loading || tocSections.length === 0}
              aria-haspopup="dialog"
              aria-expanded={tocOpen}
              title="大纲目录"
              className="flex h-7 items-center gap-1.5 rounded-md border border-line bg-white px-2 text-[10px] text-[#4A4A4A] transition-colors hover:border-[#CFCFCB] hover:bg-[#F9F9F7] disabled:cursor-not-allowed disabled:opacity-40"
            >
              <List size={12} strokeWidth={1.9} aria-hidden="true" />
              目录
            </button>
            {tocOpen && tocSections.length > 0 ? (
              <div
                role="dialog"
                aria-label="Markdown 大纲目录"
                className="menu-enter absolute right-0 top-[calc(100%+7px)] z-50 max-h-[440px] w-[320px] overflow-y-auto rounded-lg border border-[#DDDDD8] bg-white p-2 shadow-[0_18px_54px_rgba(20,20,20,0.16)]"
              >
                {tocSections.map((sec) => (
                  <button
                    key={sec.section}
                    type="button"
                    onClick={() => {
                      setTocOpen(false)
                      scrollToSection(sec.section, true)
                    }}
                    className={`block w-full truncate rounded px-2 py-1.5 text-left text-[11.5px] transition-colors ${
                      activeSection === sec.section
                        ? 'bg-[#F0F0EB] font-medium text-ink'
                        : 'text-[#454540] hover:bg-[#F5F5F2]'
                    }`}
                    style={{ paddingLeft: `${8 + Math.min(3, sec.level - 1) * 14}px` }}
                    title={sec.breadcrumb}
                  >
                    {sec.title}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        </div>
      </div>

      {/* Floating text-selection toolbar for highlighting or targeted margin notes */}
      {selectionPopover ? (
        <div
          ref={toolbarRef}
          role="toolbar"
          aria-label="选中文本操作"
          style={{
            left: `${selectionPopover.x}px`,
            top: `${selectionPopover.y}px`,
          }}
          className="fixed z-50 flex -translate-x-1/2 -translate-y-full items-center gap-0.5 rounded-lg border border-[#2F2F2C] bg-[#1F1F1D] p-1 text-[#F4F3EF] shadow-[0_10px_28px_rgba(0,0,0,0.28)]"
        >
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() =>
              void runExplain({
                section: selectionPopover.section,
                mode: 'hint',
                quoteOverride: selectionPopover.text,
              })
            }
            className="inline-flex h-6 items-center gap-1 rounded px-2 text-[11px] hover:bg-white/10"
            title="针对选中内容给渐进思路提示"
          >
            <Lightbulb size={11} aria-hidden="true" />
            提示
          </button>
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() =>
              void runExplain({
                section: selectionPopover.section,
                mode: 'expand',
                quoteOverride: selectionPopover.text,
              })
            }
            className="inline-flex h-6 items-center gap-1 rounded px-2 text-[11px] hover:bg-white/10"
            title="展开背景、原理与易混对比"
          >
            <Sparkles size={11} aria-hidden="true" />
            展开
          </button>
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() =>
              void runExplain({
                section: selectionPopover.section,
                mode: 'verify',
                quoteOverride: selectionPopover.text,
              })
            }
            className="inline-flex h-6 items-center gap-1 rounded px-2 text-[11px] hover:bg-white/10"
            title="对照库内原书与事实排查误差"
          >
            <ShieldCheck size={11} aria-hidden="true" />
            核查
          </button>
          <span className="mx-0.5 h-3.5 w-px bg-white/15" aria-hidden="true" />
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => void handleQuickHighlightSelection()}
            className="inline-flex h-6 items-center gap-1 rounded px-2 text-[11px] hover:bg-white/10"
            title="保存为持久标注"
          >
            <BookmarkPlus size={11} aria-hidden="true" />
            标注
          </button>
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              const sec = sections.find((item) => item.section === selectionPopover.section)
              onSendToChat({
                text: buildFollowUpPrompt({
                  docName: document.name,
                  heading: sec?.breadcrumb ?? '',
                  quote: selectionPopover.text,
                  mode: 'expand',
                }),
              })
              setSelectionPopover(null)
              window.getSelection()?.removeAllRanges()
            }}
            className="inline-flex h-6 items-center gap-1 rounded px-2 text-[11px] hover:bg-white/10"
            title="发送到右侧问答面板继续讨论"
          >
            <MessageSquare size={11} aria-hidden="true" />
            问右侧
          </button>
        </div>
      ) : null}

      <div ref={scrollerRef} className="relative min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-7">
        {loading && !loadError ? (
          <div className="flex h-full flex-col items-center justify-center gap-3">
            <Loader2 size={20} className="animate-spin text-[#8B8B86]" aria-hidden="true" />
            <span className="text-[12px] text-muted">正在加载 Markdown 文档…</span>
          </div>
        ) : loadError ? (
          <div className="flex h-full flex-col items-center justify-center px-6 text-center">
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
        ) : (
          <article
            ref={articleRef}
            aria-label="Markdown 正文"
            className="mx-auto w-full max-w-[840px] rounded-xl border border-line/90 bg-white px-6 py-7 shadow-[0_1px_4px_rgba(0,0,0,0.03)] sm:px-10 sm:py-9"
          >
            <div className="mb-5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line/80 bg-[#FAFAF8] px-3.5 py-2 text-[11px] text-[#666660]">
              <span>
                划选任意段落或表格行，或悬停小节右上角，可就地生成
                <strong className="mx-1 font-medium text-[#353530]">渐进提示 / 展开补全 / 对照核查</strong>
                伴读边注。
              </span>
              {compareDocIds.length > 0 ? (
                <span className="shrink-0 font-mono text-[10px] text-[#166534]">
                  核查对照库内 {compareDocIds.length} 份已勾选资料
                </span>
              ) : (
                <span className="shrink-0 text-[10px] text-[#888882]">
                  勾选原书 PDF 后，「核查」可自动对照原书出处
                </span>
              )}
            </div>

            <div className="space-y-5">
              {sections.map((sec) => {
                const isCited =
                  highlight?.chunk.doc_id === document.id &&
                  highlight.chunk.page === sec.section
                const isFlashing = flashSection === sec.section
                const citeColor = isCited
                  ? materialMeta(highlight.kind).color
                  : docPalette.color
                const citeRgb = isCited
                  ? materialMeta(highlight.kind).rgb
                  : docPalette.rgb
                const draft = drafts[sec.section]
                const pinnedList = annotationsBySection.get(sec.section) ?? []
                const subtree = collectSectionSubtree(sections, sec.section)
                const hasSubtree = (subtree?.childCount ?? 0) > 0

                return (
                  <section
                    key={sec.section}
                    data-section={sec.section}
                    ref={(node) => {
                      if (node) {
                        sectionRefs.current.set(sec.section, node)
                      } else {
                        sectionRefs.current.delete(sec.section)
                      }
                    }}
                    onClick={() => setActiveSection(sec.section)}
                    style={
                      isCited
                        ? {
                            borderLeftColor: citeColor,
                            backgroundColor: `rgba(${citeRgb}, ${isFlashing ? 0.08 : 0.035})`,
                          }
                        : undefined
                    }
                    className={`group/sec relative scroll-mt-4 rounded-lg px-3 py-2 transition-colors ${
                      isCited ? 'border-l-[3px] pl-4' : 'hover:bg-[#FCFBF9]'
                    }`}
                  >
                    {/* Per-section subtle action strip */}
                    <div
                      className={`mb-1 flex items-center justify-end gap-1 transition-opacity ${
                        draft
                          ? 'opacity-100'
                          : 'opacity-0 group-hover/sec:opacity-100 group-focus-within/sec:opacity-100'
                      }`}
                    >
                      <span className="mr-auto font-mono text-[9.5px] text-[#9A9A94]">
                        第 {sec.section} 节 · L{sec.line_start}
                        {sec.line_end > sec.line_start ? `–${sec.line_end}` : ''}
                        {hasSubtree ? `（含 ${subtree?.childCount} 个子节）` : ''}
                      </span>
                      {(['hint', 'expand', 'verify'] as ExplainMode[]).map((modeKey) => {
                        const meta = EXPLAIN_MODE_META[modeKey]
                        const activeMode = draft?.mode === modeKey && draft.loading
                        return (
                          <button
                            key={modeKey}
                            type="button"
                            disabled={draft?.loading}
                            onClick={(e) => {
                              e.stopPropagation()
                              void runExplain({ section: sec.section, mode: modeKey })
                            }}
                            title={`${meta.label}：${meta.description}${hasSubtree ? '（包含本节及全部子节）' : ''}`}
                            className={`inline-flex h-6 items-center gap-1 rounded border px-2 text-[10.5px] transition-colors disabled:opacity-50 ${
                              modeKey === 'hint'
                                ? 'border-[#E6D9BE] bg-[#FFFBF2] text-[#8A5B18] hover:bg-[#FAF0D7]'
                                : modeKey === 'verify'
                                  ? 'border-[#D2E3D7] bg-[#F5FBF7] text-[#1F5E3B] hover:bg-[#E7F5EC]'
                                  : 'border-[#D4E1F7] bg-[#F5F9FF] text-[#1D4ED8] hover:bg-[#E8F0FE]'
                            }`}
                          >
                            {activeMode ? (
                              <Loader2 size={10} className="animate-spin" aria-hidden="true" />
                            ) : modeKey === 'hint' ? (
                              <Lightbulb size={10} aria-hidden="true" />
                            ) : modeKey === 'verify' ? (
                              <ShieldCheck size={10} aria-hidden="true" />
                            ) : (
                              <Sparkles size={10} aria-hidden="true" />
                            )}
                            {meta.shortLabel}
                          </button>
                        )
                      })}
                    </div>

                    {isCited && highlight ? (
                      <div
                        className="mb-2.5 flex items-start gap-2 rounded-md border px-3 py-1.5 text-[11.5px] leading-5"
                        style={{
                          borderColor: `rgba(${citeRgb}, 0.25)`,
                          backgroundColor: `rgba(${citeRgb}, 0.06)`,
                          color: citeColor,
                        }}
                      >
                        <span className="shrink-0 font-mono text-[10px] font-semibold">
                          引用定位
                        </span>
                        <span className="line-clamp-2 min-w-0 flex-1 text-[#2E2E2B]">
                          <InlineMarkdown content={highlight.chunk.text} />
                        </span>
                      </div>
                    ) : null}

                    {/* Rendered Markdown section body */}
                    <div className="min-w-0">
                      <ReactMarkdown
                        remarkPlugins={[remarkGfm, remarkMath]}
                        rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: false }]]}
                        components={MD_COMPONENTS}
                      >
                        {sec.markdown}
                      </ReactMarkdown>
                    </div>

                    {/* Anchored AI Margin Note Draft Card */}
                    {draft ? (
                      <div
                        data-margin-note="true"
                        className="mt-3 rounded-lg border border-[#DDDCD4] bg-[#FCFCFA] p-3.5 shadow-[0_2px_10px_rgba(20,20,20,0.05)]"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/80 pb-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="inline-flex items-center gap-1 rounded bg-[#EFEFEA] px-1.5 py-0.5 text-[10.5px] font-medium text-[#353530]">
                              {EXPLAIN_MODE_META[draft.mode].label}
                            </span>
                            {draft.result?.verdict ? (
                              <span
                                className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10.5px] font-medium ${
                                  VERDICT_META[draft.result.verdict].badgeClass
                                }`}
                              >
                                {VERDICT_META[draft.result.verdict].label}
                              </span>
                            ) : null}
                            {draft.result && draft.result.compared_docs.length > 0 ? (
                              <span className="text-[10.5px] text-[#5F6F62]">
                                对照：{draft.result.compared_docs.join('、')}
                              </span>
                            ) : null}
                          </div>

                          <div className="flex items-center gap-1">
                            {(['hint', 'expand', 'verify'] as ExplainMode[]).map((m) => (
                              <button
                                key={m}
                                type="button"
                                disabled={draft.loading || draft.mode === m}
                                onClick={() =>
                                  void runExplain({
                                    section: draft.section,
                                    mode: m,
                                    quoteOverride: draft.quote,
                                    userNote: draft.userNote,
                                  })
                                }
                                className={`rounded px-1.5 py-0.5 text-[10px] transition-colors ${
                                  draft.mode === m
                                    ? 'bg-[#262624] text-white'
                                    : 'text-[#6A6A64] hover:bg-[#EFEFEA] hover:text-ink'
                                } disabled:cursor-default`}
                              >
                                {EXPLAIN_MODE_META[m].shortLabel}
                              </button>
                            ))}
                            <button
                              type="button"
                              onClick={() => {
                                explainControllersRef.current.get(sec.section)?.abort()
                                setDrafts((current) => {
                                  const next = { ...current }
                                  delete next[sec.section]
                                  return next
                                })
                              }}
                              aria-label="关闭边注"
                              className="ml-1 flex h-5 w-5 items-center justify-center rounded text-[#8A8A84] hover:bg-[#EFEFEA] hover:text-ink"
                            >
                              <X size={12} aria-hidden="true" />
                            </button>
                          </div>
                        </div>

                        {/* Optional target excerpt preview if user selected a specific passage */}
                        {draft.quote.length < draft.sectionText.length - 20 ? (
                          <p className="mt-2 line-clamp-2 border-l-2 border-[#D4D4CE] pl-2.5 text-[11.5px] text-[#6B6B65]">
                            针对选中：{draft.quote}
                          </p>
                        ) : null}

                        {/* Optional reader thought / custom question for high-ownership feedback */}
                        <form
                          className="mt-2.5 flex items-center gap-1.5"
                          onSubmit={(e) => {
                            e.preventDefault()
                            void runExplain({
                              section: draft.section,
                              mode: draft.mode,
                              quoteOverride: draft.quote,
                              userNote: draft.userNote,
                            })
                          }}
                        >
                          <input
                            type="text"
                            value={draft.userNote}
                            onChange={(e) =>
                              setDrafts((current) => {
                                const prev = current[sec.section]
                                if (!prev) {
                                  return current
                                }
                                return {
                                  ...current,
                                  [sec.section]: { ...prev, userNote: e.target.value },
                                }
                              })
                            }
                            placeholder="写下你的理解或追问（回车让 AI 针对性反馈或核查）…"
                            className="h-7 min-w-0 flex-1 rounded-md border border-line bg-white px-2.5 text-[11.5px] text-ink placeholder:text-[#9A9A94] focus:border-accent/55 focus:outline-none"
                          />
                          <button
                            type="submit"
                            disabled={draft.loading}
                            className="h-7 shrink-0 rounded-md border border-line bg-white px-2.5 text-[11px] text-[#454540] transition-colors hover:bg-[#F3F3EE] disabled:opacity-40"
                          >
                            重新生成
                          </button>
                        </form>

                        {draft.loading ? (
                          <div className="mt-3 flex items-center gap-2 py-2 text-[12px] text-muted">
                            <Loader2 size={14} className="animate-spin" aria-hidden="true" />
                            <span>
                              正在生成{EXPLAIN_MODE_META[draft.mode].label}
                              {draft.mode === 'verify' && compareDocIds.length > 0
                                ? '并对照库内原书…'
                                : '…'}
                            </span>
                          </div>
                        ) : draft.error ? (
                          <div className="mt-3 rounded-md border border-[#EDD0D0] bg-[#FFF8F8] px-3 py-2 text-[12px] text-[#983434]">
                            {draft.error}
                          </div>
                        ) : draft.result ? (
                          <div className="mt-3 space-y-2.5">
                            <p className="text-[13px] font-medium leading-[1.6] text-ink">
                              {draft.result.summary}
                            </p>

                            {/* Progressive layers */}
                            <div className="space-y-2">
                              {draft.result.layers
                                .slice(0, draft.revealedLayers)
                                .map((layer, layerIdx) => (
                                  <div
                                    key={`${layer.title}-${layerIdx}`}
                                    className="rounded-md border border-line/80 bg-white px-3 py-2.5"
                                  >
                                    <p className="mb-1.5 font-mono text-[10.5px] font-semibold text-[#5A5A54]">
                                      {layer.title}
                                    </p>
                                    <MarkdownAnswer
                                      content={layer.body}
                                      citations={draft.result?.citations ?? {}}
                                      materialKinds={materialKinds}
                                      activeChunkId={highlight?.chunk.id ?? null}
                                      streaming={false}
                                      settings={settings}
                                      onJump={onJump}
                                    />
                                  </div>
                                ))}

                              {draft.revealedLayers < draft.result.layers.length ? (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setDrafts((current) => {
                                      const prev = current[sec.section]
                                      if (!prev || !prev.result) {
                                        return current
                                      }
                                      return {
                                        ...current,
                                        [sec.section]: {
                                          ...prev,
                                          revealedLayers: Math.min(
                                            prev.result.layers.length,
                                            prev.revealedLayers + 1,
                                          ),
                                        },
                                      }
                                    })
                                  }
                                  className="inline-flex h-7 items-center gap-1.5 rounded-md border border-dashed border-[#CFCFC8] bg-white px-3 text-[11.5px] font-medium text-[#3D3D38] transition-colors hover:border-accent/60 hover:text-accent"
                                >
                                  <ChevronDown size={13} aria-hidden="true" />
                                  展开下一层（
                                  {draft.result.layers[draft.revealedLayers]?.title ||
                                    `第 ${draft.revealedLayers + 1} 层`}
                                  ，还剩 {draft.result.layers.length - draft.revealedLayers} 层）
                                </button>
                              ) : null}
                            </div>

                            {/* Caveats / verification flags */}
                            {draft.result.caveats.length > 0 ? (
                              <div className="rounded-md border border-[#EBD8B5] bg-[#FFFBF2] px-3 py-2 text-[12px] leading-[1.6] text-[#7C4F12]">
                                <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold">
                                  <AlertTriangle size={12} aria-hidden="true" />
                                  留意 / 核查提醒
                                </div>
                                <ul className="list-disc space-y-1 pl-4">
                                  {draft.result.caveats.map((item, idx) => (
                                    <li key={idx}>
                                      <InlineMarkdown content={item} className="!text-[12px]" />
                                    </li>
                                  ))}
                                </ul>
                              </div>
                            ) : null}

                            {/* Self-check prompt */}
                            {draft.result.check_question ? (
                              <div className="flex items-start gap-2 rounded-md border border-[#D7E4F8] bg-[#F5F9FF] px-3 py-2 text-[12px] leading-[1.6] text-[#1E3A8A]">
                                <HelpCircle
                                  size={13}
                                  className="mt-0.5 shrink-0"
                                  aria-hidden="true"
                                />
                                <span>
                                  <strong className="font-semibold">自测一下：</strong>
                                  <InlineMarkdown content={draft.result.check_question} className="!text-[12px]" />
                                </span>
                              </div>
                            ) : null}

                            {/* Explicit user-confirmation actions */}
                            <div className="flex flex-wrap items-center gap-1.5 border-t border-line/70 pt-2.5">
                              <button
                                type="button"
                                disabled={draft.pinned}
                                onClick={() => void handlePinMarginNote(draft)}
                                className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-white px-2.5 text-[11px] text-[#353530] transition-colors hover:bg-[#F3F3EE] disabled:border-[#BBF7D0] disabled:bg-[#F0FDF4] disabled:text-[#166534]"
                              >
                                {draft.pinned ? (
                                  <Check size={11.5} aria-hidden="true" />
                                ) : (
                                  <Pin size={11.5} aria-hidden="true" />
                                )}
                                {draft.pinned ? '已钉为伴读边注' : '钉为伴读边注'}
                              </button>
                              <button
                                type="button"
                                disabled={draft.cardAdded}
                                onClick={() => void handleSaveCardFromDraft(draft)}
                                className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-white px-2.5 text-[11px] text-[#353530] transition-colors hover:bg-[#F3F3EE] disabled:border-[#BBF7D0] disabled:bg-[#F0FDF4] disabled:text-[#166534]"
                              >
                                {draft.cardAdded ? (
                                  <Check size={11.5} aria-hidden="true" />
                                ) : (
                                  <GraduationCap size={12} aria-hidden="true" />
                                )}
                                {draft.cardAdded ? '已加入复习收件箱' : '加入复习卡'}
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  onSendToChat({
                                    text: buildFollowUpPrompt({
                                      docName: document.name,
                                      heading: draft.heading,
                                      quote: draft.quote,
                                      mode: draft.mode,
                                      result: draft.result,
                                    }),
                                    mode: draft.mode === 'hint' ? 'socratic' : 'quick',
                                  })
                                }
                                className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[11px] text-[#5B5B56] transition-colors hover:bg-[#EFEFEA] hover:text-ink"
                              >
                                <MessageSquare size={11.5} aria-hidden="true" />
                                {draft.mode === 'hint' ? '转到右侧深学' : '转到右侧追问'}
                              </button>
                            </div>
                          </div>
                        ) : null}
                      </div>
                    ) : null}

                    {/* Saved persistent pinned margin notes / annotations for this section */}
                    {pinnedList.length > 0 ? (
                      <div data-margin-note="true" className="mt-2.5 space-y-1.5">
                        {pinnedList.map((ann) => {
                          const isExpanded = Boolean(expandedPins[ann.storageId])
                          const preview = ann.note
                            ? ann.note.split('\n')[0]
                            : ann.quote
                          return (
                            <div
                              key={ann.storageId}
                              className="rounded-md border border-[#E4E3DC] bg-[#FAF9F5] text-[12px]"
                            >
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedPins((current) => ({
                                    ...current,
                                    [ann.storageId]: !current[ann.storageId],
                                  }))
                                }
                                className="flex w-full items-center gap-1.5 px-2.5 py-1.5 text-left text-[#4A4A44] hover:bg-[#F3F2EC]"
                              >
                                {isExpanded ? (
                                  <ChevronDown size={12} className="shrink-0" aria-hidden="true" />
                                ) : (
                                  <ChevronRight size={12} className="shrink-0" aria-hidden="true" />
                                )}
                                <Pin
                                  size={10.5}
                                  className="shrink-0 text-[#8A5B18]"
                                  aria-hidden="true"
                                />
                                <span className="truncate font-medium">
                                  {ann.note ? '伴读边注' : '高亮标注'}
                                </span>
                                <span className="min-w-0 flex-1 truncate text-[#6F6F68]">
                                  · {preview}
                                </span>
                              </button>
                              {isExpanded ? (
                                <div className="space-y-2 border-t border-line/70 px-3 py-2.5">
                                  {ann.quote ? (
                                    <div className="line-clamp-2 border-l-2 border-[#D4D4CE] pl-2.5 text-[11.5px] leading-5 text-[#686862]">
                                      <InlineMarkdown content={ann.quote} className="!text-[11.5px] !text-[#686862]" />
                                    </div>
                                  ) : null}
                                  {ann.note ? (
                                    <div className="text-[12.5px]">
                                      <MarkdownAnswer
                                        content={ann.note}
                                        citations={{}}
                                        materialKinds={materialKinds}
                                        activeChunkId={null}
                                        streaming={false}
                                        settings={settings}
                                        onJump={onJump}
                                      />
                                    </div>
                                  ) : null}
                                  <div className="flex items-center gap-2 pt-1">
                                    <button
                                      type="button"
                                      onClick={() =>
                                        void addCard(ann).then(() =>
                                          onNotice('已加入待审复习收件箱。'),
                                        )
                                      }
                                      className="inline-flex h-6 items-center gap-1 rounded border border-line bg-white px-2 text-[10.5px] text-[#454540] hover:bg-[#F3F3EE]"
                                    >
                                      <GraduationCap size={11} aria-hidden="true" />
                                      转复习卡
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => void removeAnnotation(ann.storageId)}
                                      className="inline-flex h-6 items-center gap-1 rounded px-2 text-[10.5px] text-[#8B4444] hover:bg-[#FDECEC]"
                                    >
                                      <Trash2 size={11} aria-hidden="true" />
                                      删除
                                    </button>
                                  </div>
                                </div>
                              ) : null}
                            </div>
                          )
                        })}
                      </div>
                    ) : null}
                  </section>
                )
              })}
            </div>
          </article>
        )}
      </div>
    </div>
  )
}
