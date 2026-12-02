import {
  memo,
  useCallback,
  useEffect,
  useRef,
  useState,
} from 'react'
import type { PointerEvent as ReactPointerEvent, RefObject } from 'react'
import {
  AlertCircle,
  Crop,
  Loader2,
  Minus,
  Plus,
  RotateCw,
} from 'lucide-react'
import * as pdfjs from 'pdfjs-dist'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { ApiError, fetchDocumentBytes } from '../lib/api'
import { cropPdfCanvas, extractPageText } from '../lib/snip'
import { DocumentLibrary } from './DocumentLibrary'
import type {
  BBox,
  DocumentMeta,
  HighlightTarget,
  MaterialKind,
  SnipAttachment,
} from '../types'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

const ZOOM_MIN = 0.5
const ZOOM_MAX = 3
const ZOOM_STEP = 0.15
const FIT_PADDING = 48
const MAX_FIT_WIDTH = 1400
const MIN_SNIP_SIZE = 0.006

interface PdfViewerProps {
  document: DocumentMeta
  documents: DocumentMeta[]
  selectedDocumentIds: ReadonlySet<string>
  busy: boolean
  highlight: HighlightTarget | null
  onSelectDocument: (docId: string) => void
  onToggleDocument: (docId: string) => void
  onRequestAdd: (kind: MaterialKind) => void
  onSnip: (attachment: SnipAttachment) => void
  onNotice: (message: string) => void
  onDeleteDocument: (docId: string) => void
  onReparseDocument: (docId: string) => void
}

interface PageSize {
  width: number
  height: number
}

interface SnipDrag {
  page: number
  startX: number
  startY: number
  currentX: number
  currentY: number
}

function normalizeDrag(drag: SnipDrag): BBox {
  return [
    Math.min(drag.startX, drag.currentX),
    Math.min(drag.startY, drag.currentY),
    Math.max(drag.startX, drag.currentX),
    Math.max(drag.startY, drag.currentY),
  ]
}

export function PdfViewer({
  document,
  documents,
  selectedDocumentIds,
  busy,
  highlight,
  onSelectDocument,
  onToggleDocument,
  onRequestAdd,
  onSnip,
  onNotice,
  onDeleteDocument,
  onReparseDocument,
}: PdfViewerProps) {
  const scrollerRef = useRef<HTMLDivElement>(null)
  const pageRefs = useRef(new Map<number, HTMLDivElement>())
  const lastHandledJump = useRef(-1)
  const snipDragRef = useRef<SnipDrag | null>(null)
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [pageSizes, setPageSizes] = useState<PageSize[]>([])
  const [containerWidth, setContainerWidth] = useState(0)
  const [zoom, setZoom] = useState(1)
  const [currentPage, setCurrentPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [snipMode, setSnipMode] = useState(false)
  const [snipDrag, setSnipDrag] = useState<SnipDrag | null>(null)
  const [capturingSnip, setCapturingSnip] = useState(false)

  useEffect(() => {
    setZoom(1)
    setCurrentPage(1)
    setLoadError(null)
    setSnipMode(false)
    setSnipDrag(null)
    snipDragRef.current = null
  }, [document.id])

  useEffect(() => {
    const scroller = scrollerRef.current
    if (!scroller) {
      return
    }
    const updateWidth = () => {
      setContainerWidth(scroller.getBoundingClientRect().width)
    }
    updateWidth()
    const observer = new ResizeObserver(updateWidth)
    observer.observe(scroller)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    let disposed = false
    let loadingTask: ReturnType<typeof pdfjs.getDocument> | null = null
    const controller = new AbortController()
    const scroller = scrollerRef.current

    pageRefs.current.clear()
    setPdf(null)
    setPageSizes([])
    setLoading(true)
    setLoadError(null)
    setCurrentPage(1)
    lastHandledJump.current = -1
    scroller?.scrollTo({ top: 0, behavior: 'auto' })

    const load = async () => {
      try {
        const bytes = await fetchDocumentBytes(document.id, controller.signal)
        if (disposed) {
          return
        }

        loadingTask = pdfjs.getDocument({
          data: new Uint8Array(bytes),
          cMapUrl: `${import.meta.env.BASE_URL}pdfjs/cmaps/`,
          cMapPacked: true,
          iccUrl: `${import.meta.env.BASE_URL}pdfjs/iccs/`,
          standardFontDataUrl: `${import.meta.env.BASE_URL}pdfjs/standard_fonts/`,
          wasmUrl: `${import.meta.env.BASE_URL}pdfjs/wasm/`,
        })
        const loadedPdf = await loadingTask.promise
        if (disposed) {
          return
        }

        const sizes = await Promise.all(
          Array.from({ length: loadedPdf.numPages }, async (_value, index) => {
            const page = await loadedPdf.getPage(index + 1)
            const viewport = page.getViewport({ scale: 1 })
            return { width: viewport.width, height: viewport.height }
          }),
        )
        if (disposed) {
          return
        }

        setPdf(loadedPdf)
        setPageSizes(sizes)
        setLoading(false)
      } catch (error) {
        if (disposed || controller.signal.aborted) {
          return
        }
        const message =
          error instanceof ApiError || error instanceof Error
            ? error.message
            : '无法加载这个 PDF。'
        setLoadError(message)
        setLoading(false)
      }
    }

    void load()

    return () => {
      disposed = true
      controller.abort()
      if (loadingTask) {
        void loadingTask.destroy()
      }
    }
  }, [document.id, reloadKey])

  const fitWidth = Math.max(
    280,
    Math.min(containerWidth - FIT_PADDING, MAX_FIT_WIDTH),
  )
  const displayWidth = Math.max(200, Math.round(fitWidth * zoom))
  const innerWidth = Math.max(containerWidth, displayWidth + FIT_PADDING)
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches

  const registerPage = useCallback((pageNumber: number, node: HTMLDivElement | null) => {
    if (node) {
      pageRefs.current.set(pageNumber, node)
    } else {
      pageRefs.current.delete(pageNumber)
    }
  }, [])

  const closeSnipMode = useCallback(() => {
    setSnipMode(false)
    setSnipDrag(null)
    snipDragRef.current = null
  }, [])

  const toggleSnipMode = () => {
    if (loading || !pdf || capturingSnip) {
      return
    }
    if (snipMode) {
      closeSnipMode()
    } else {
      setSnipMode(true)
    }
  }

  useEffect(() => {
    if (loading || !pdf) {
      return
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.repeat || event.metaKey || event.ctrlKey || event.altKey) {
        return
      }
      if (window.document.querySelector('[role="dialog"]')) {
        return
      }
      const target = event.target
      if (
        target instanceof HTMLElement &&
        target.closest(
          'input, textarea, select, [contenteditable="true"], [role="dialog"]',
        )
      ) {
        return
      }

      if (event.key.toLowerCase() === 's') {
        event.preventDefault()
        setSnipDrag(null)
        snipDragRef.current = null
        setSnipMode((current) => !current)
      } else if (event.key === 'Escape' && snipMode) {
        event.preventDefault()
        closeSnipMode()
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [closeSnipMode, loading, pdf, snipMode])

  useEffect(() => {
    const scroller = scrollerRef.current
    if (!scroller) {
      return
    }

    let frame: number | null = null
    const updateCurrentPage = () => {
      if (frame !== null) {
        return
      }
      frame = window.requestAnimationFrame(() => {
        frame = null
        const scrollerRect = scroller.getBoundingClientRect()
        const probeY = scrollerRect.top + scrollerRect.height * 0.35
        const entries = Array.from(pageRefs.current.entries()).sort(
          (left, right) => left[0] - right[0],
        )
        let activePage = 1
        for (const [pageNumber, element] of entries) {
          const rect = element.getBoundingClientRect()
          if (rect.top <= probeY) {
            activePage = pageNumber
          }
          if (rect.top > probeY) {
            break
          }
        }
        setCurrentPage((current) => (current === activePage ? current : activePage))
      })
    }

    scroller.addEventListener('scroll', updateCurrentPage, { passive: true })
    updateCurrentPage()
    return () => {
      scroller.removeEventListener('scroll', updateCurrentPage)
      if (frame !== null) {
        window.cancelAnimationFrame(frame)
      }
    }
  }, [pdf, pageSizes.length, displayWidth])

  useEffect(() => {
    if (!highlight || !pdf || pageSizes.length === 0) {
      return
    }
    if (lastHandledJump.current === highlight.nonce) {
      return
    }

    const scroller = scrollerRef.current
    const pageElement = pageRefs.current.get(highlight.chunk.page)
    if (!scroller || !pageElement) {
      return
    }

    const firstBBox = highlight.chunk.bboxes.reduce(
      (top, bbox) => (bbox[1] < top[1] ? bbox : top),
      highlight.chunk.bboxes[0],
    )
    if (!firstBBox) {
      return
    }

    lastHandledJump.current = highlight.nonce
    const scrollerRect = scroller.getBoundingClientRect()
    const pageRect = pageElement.getBoundingClientRect()
    const targetTop =
      scroller.scrollTop +
      (pageRect.top - scrollerRect.top) +
      firstBBox[1] * pageRect.height -
      Math.min(180, scroller.clientHeight * 0.2)
    const targetLeft =
      scroller.scrollLeft +
      (pageRect.left - scrollerRect.left) +
      ((firstBBox[0] + firstBBox[2]) / 2) * pageRect.width -
      scroller.clientWidth / 2

    scroller.scrollTo({
      top: Math.max(0, targetTop),
      left: Math.max(0, targetLeft),
      behavior: reducedMotion ? 'auto' : 'smooth',
    })
  }, [highlight, pdf, pageSizes.length, reducedMotion])

  const beginSnip = useCallback(
    (pageNumber: number, x: number, y: number) => {
      if (!snipMode) {
        return
      }
      const drag: SnipDrag = {
        page: pageNumber,
        startX: x,
        startY: y,
        currentX: x,
        currentY: y,
      }
      snipDragRef.current = drag
      setSnipDrag(drag)
    },
    [snipMode],
  )

  const moveSnip = useCallback((pageNumber: number, x: number, y: number) => {
    const current = snipDragRef.current
    if (!current || current.page !== pageNumber) {
      return
    }
    const next = { ...current, currentX: x, currentY: y }
    snipDragRef.current = next
    setSnipDrag(next)
  }, [])

  const cancelSnip = useCallback(() => {
    snipDragRef.current = null
    setSnipDrag(null)
  }, [])

  const captureSnip = useCallback(
    async (pageNumber: number, bbox: BBox) => {
      const pageElement = pageRefs.current.get(pageNumber)
      const canvas = pageElement?.querySelector('canvas')

      if (
        !pdf ||
        !canvas ||
        canvas.width < 2 ||
        canvas.height < 2 ||
        canvas.dataset.rendered !== 'true'
      ) {
        onNotice('该页面还没有完成渲染，请稍后再框选。')
        return
      }

      setCapturingSnip(true)
      try {
        const cropped = cropPdfCanvas(canvas, bbox)
        let pageText = ''
        try {
          pageText = await extractPageText(pdf, pageNumber)
        } catch {
          // The backend can fall back to stored chunks for page context.
          pageText = ''
        }

        onSnip({
          id: `${document.id}-${pageNumber}-${Date.now()}`,
          docId: document.id,
          docName: document.name,
          page: pageNumber,
          imageBase64: cropped.imageBase64,
          previewUrl: cropped.previewUrl,
          pageText,
          width: cropped.width,
          height: cropped.height,
        })
        closeSnipMode()
      } catch {
        onNotice('框选截图失败，请重试。')
      } finally {
        setCapturingSnip(false)
      }
    },
    [closeSnipMode, document.id, document.name, onNotice, onSnip, pdf],
  )

  const finishSnip = useCallback(
    (pageNumber: number, x: number, y: number) => {
      const current = snipDragRef.current
      snipDragRef.current = null
      setSnipDrag(null)
      if (!current || current.page !== pageNumber) {
        return
      }

      const bbox: BBox = [
        Math.min(current.startX, x),
        Math.min(current.startY, y),
        Math.max(current.startX, x),
        Math.max(current.startY, y),
      ]
      if (
        bbox[2] - bbox[0] < MIN_SNIP_SIZE ||
        bbox[3] - bbox[1] < MIN_SNIP_SIZE
      ) {
        return
      }

      void captureSnip(pageNumber, bbox)
    },
    [captureSnip],
  )

  const zoomOut = () => {
    setZoom((value) => Math.max(ZOOM_MIN, Number((value - ZOOM_STEP).toFixed(2))))
  }

  const zoomIn = () => {
    setZoom((value) => Math.min(ZOOM_MAX, Number((value + ZOOM_STEP).toFixed(2))))
  }

  const controlsDisabled = loading || !pdf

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
            onDeleteDocument={onDeleteDocument}
            onReparseDocument={onReparseDocument}
          />
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <span className="min-w-[52px] text-right font-mono text-[11px] tabular-nums text-muted">
            {pdf ? `${currentPage} / ${pdf.numPages}` : `${document.pages} 页`}
          </span>

          <div className="flex h-7 items-center rounded-md border border-line bg-white">
            <button
              type="button"
              onClick={zoomOut}
              disabled={controlsDisabled || zoom <= ZOOM_MIN}
              aria-label="缩小"
              className="flex h-full w-7 items-center justify-center text-[#4A4A4A] transition-colors hover:bg-[#F5F5F2] disabled:cursor-not-allowed disabled:opacity-35"
            >
              <Minus size={12} aria-hidden="true" />
            </button>
            <span className="w-9 select-none text-center font-mono text-[9.5px] tabular-nums text-muted">
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              onClick={zoomIn}
              disabled={controlsDisabled || zoom >= ZOOM_MAX}
              aria-label="放大"
              className="flex h-full w-7 items-center justify-center text-[#4A4A4A] transition-colors hover:bg-[#F5F5F2] disabled:cursor-not-allowed disabled:opacity-35"
            >
              <Plus size={12} aria-hidden="true" />
            </button>
          </div>

          <button
            type="button"
            onClick={() => setZoom(1)}
            disabled={controlsDisabled || zoom === 1}
            title="缩放至适合栏宽"
            className="h-7 rounded-md px-2 font-mono text-[10px] text-[#4A4A4A] transition-colors hover:bg-[#F5F5F2] disabled:cursor-not-allowed disabled:opacity-35"
          >
            适合宽度
          </button>

          <span className="h-4 w-px bg-line" aria-hidden="true" />

          <button
            type="button"
            onClick={toggleSnipMode}
            disabled={controlsDisabled || capturingSnip}
            aria-label="框选提问（快捷键 S）"
            aria-keyshortcuts="S"
            aria-pressed={snipMode}
            title="框选提问（S）"
            className={`flex h-7 items-center gap-1.5 rounded-md border px-2 text-[10px] transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
              snipMode
                ? 'border-accent/40 bg-accent/10 text-accent'
                : 'border-line bg-white text-[#4A4A4A] hover:border-[#CFCFCB] hover:bg-[#F9F9F7]'
            }`}
          >
            {capturingSnip ? (
              <Loader2 size={12} className="animate-spin" aria-hidden="true" />
            ) : (
              <Crop size={12} strokeWidth={1.9} aria-hidden="true" />
            )}
            <span>{capturingSnip ? '截取中' : '框选提问'}</span>
            <kbd
              className={`ml-0.5 rounded border px-1 py-[1px] font-mono text-[8px] leading-none ${
                snipMode
                  ? 'border-accent/25 text-accent/70'
                  : 'border-[#E1E1DC] text-[#9A9A95]'
              }`}
            >
              S
            </kbd>
          </button>
        </div>
      </div>

      <div
        ref={scrollerRef}
        tabIndex={0}
        role="region"
        aria-label="PDF 原文"
        className={`relative min-h-0 flex-1 overflow-auto bg-[#F2F2EF] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent/25 ${
          snipMode ? 'cursor-crosshair' : ''
        }`}
      >
        {snipMode ? (
          <div
            className="pointer-events-none sticky top-3 z-30 flex h-0 justify-center"
            role="status"
          >
            <span className="inline-flex -translate-y-0 items-center gap-1.5 rounded-md border border-accent/25 bg-white/95 px-3 py-1.5 font-mono text-[10.5px] text-accent shadow-[0_4px_14px_rgba(20,20,20,0.08)] backdrop-blur-[2px]">
              <Crop size={11} strokeWidth={1.9} aria-hidden="true" />
              拖拽框选区域 · S / Esc 退出
            </span>
          </div>
        ) : null}

        {loading && !loadError ? (
          <div className="flex h-full min-h-[240px] flex-col items-center justify-center gap-3">
            <Loader2 size={20} className="animate-spin text-[#8B8B86]" aria-hidden="true" />
            <span className="text-[12px] text-muted">正在加载 PDF…</span>
          </div>
        ) : null}

        {loadError ? (
          <div className="flex h-full min-h-[240px] flex-col items-center justify-center px-6 text-center">
            <AlertCircle size={20} className="text-[#9B2C2C]" aria-hidden="true" />
            <p className="mt-3 max-w-[420px] text-[13px] leading-5 text-[#9B2C2C]">
              {loadError}
            </p>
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

        {!loading && pdf && pageSizes.length > 0 && containerWidth > 0 ? (
          <div
            className="flex flex-col items-center gap-5 py-6"
            style={{ width: innerWidth }}
          >
            {pageSizes.map((size, index) => {
              const pageNumber = index + 1
              const displayHeight = Math.max(
                1,
                Math.round(displayWidth * (size.height / size.width)),
              )
              return (
                <PdfPage
                  key={pageNumber}
                  pdf={pdf}
                  pageNumber={pageNumber}
                  displayWidth={displayWidth}
                  displayHeight={displayHeight}
                  highlight={
                    highlight?.chunk.page === pageNumber ? highlight : null
                  }
                  snipMode={snipMode}
                  snipSelection={
                    snipDrag?.page === pageNumber ? normalizeDrag(snipDrag) : null
                  }
                  onSnipStart={beginSnip}
                  onSnipMove={moveSnip}
                  onSnipEnd={finishSnip}
                  onSnipCancel={cancelSnip}
                  scrollRoot={scrollerRef}
                  registerPage={registerPage}
                />
              )
            })}
          </div>
        ) : null}
      </div>
    </div>
  )
}

interface PdfPageProps {
  pdf: PDFDocumentProxy
  pageNumber: number
  displayWidth: number
  displayHeight: number
  highlight: HighlightTarget | null
  snipMode: boolean
  snipSelection: BBox | null
  onSnipStart: (pageNumber: number, x: number, y: number) => void
  onSnipMove: (pageNumber: number, x: number, y: number) => void
  onSnipEnd: (pageNumber: number, x: number, y: number) => void
  onSnipCancel: () => void
  scrollRoot: RefObject<HTMLDivElement | null>
  registerPage: (pageNumber: number, node: HTMLDivElement | null) => void
}

function pointInElement(
  event: ReactPointerEvent<HTMLDivElement>,
): { x: number; y: number } {
  const rect = event.currentTarget.getBoundingClientRect()
  return {
    x: Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)),
    y: Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)),
  }
}

const PdfPage = memo(function PdfPage({
  pdf,
  pageNumber,
  displayWidth,
  displayHeight,
  highlight,
  snipMode,
  snipSelection,
  onSnipStart,
  onSnipMove,
  onSnipEnd,
  onSnipCancel,
  scrollRoot,
  registerPage,
}: PdfPageProps) {
  const wrapperRef = useRef<HTMLDivElement>(null)
  const [nearViewport, setNearViewport] = useState(false)

  const setWrapperRef = useCallback(
    (node: HTMLDivElement | null) => {
      wrapperRef.current = node
      registerPage(pageNumber, node)
    },
    [pageNumber, registerPage],
  )

  useEffect(() => {
    const node = wrapperRef.current
    const root = scrollRoot.current
    if (!node || !root) {
      return
    }

    // Seed initial proximity from geometry as well as IntersectionObserver.
    // Some browser lifecycles delay the first observer callback until a scroll,
    // which would otherwise leave a freshly restored document blank.
    const nodeRect = node.getBoundingClientRect()
    const rootRect = root.getBoundingClientRect()
    if (
      nodeRect.bottom >= rootRect.top - 1000 &&
      nodeRect.top <= rootRect.bottom + 1000
    ) {
      setNearViewport(true)
    }

    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[0]
        if (entry) {
          setNearViewport(entry.isIntersecting)
        }
      },
      {
        root,
        rootMargin: '1000px 0px 1000px 0px',
        threshold: 0,
      },
    )
    observer.observe(node)
    return () => observer.disconnect()
  }, [scrollRoot])

  return (
    <div
      ref={setWrapperRef}
      data-page={pageNumber}
      style={{ width: displayWidth, height: displayHeight }}
      className="relative shrink-0 overflow-hidden border border-[#E0E0DC] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(20,20,20,0.035)]"
    >
      {nearViewport ? (
        <PageCanvas
          pdf={pdf}
          pageNumber={pageNumber}
          displayWidth={displayWidth}
          displayHeight={displayHeight}
        />
      ) : null}

      {highlight ? (
        <div className="pointer-events-none absolute inset-0 z-[5]" aria-hidden="true">
          {highlight.chunk.bboxes.map((bbox, index) => (
            <span
              key={`${highlight.nonce}-${index}`}
              className={`source-highlight source-highlight--pulse ${
                highlight.kind === 'reference'
                  ? 'source-highlight--reference'
                  : ''
              }`}
              style={{
                left: `${bbox[0] * 100}%`,
                top: `${bbox[1] * 100}%`,
                width: `${(bbox[2] - bbox[0]) * 100}%`,
                height: `${(bbox[3] - bbox[1]) * 100}%`,
              }}
            />
          ))}
        </div>
      ) : null}

      {snipMode ? (
        <div
          className="absolute inset-0 z-20 cursor-crosshair touch-none select-none"
          onPointerDown={(event) => {
            if (event.button !== 0) {
              return
            }
            event.preventDefault()
            event.currentTarget.setPointerCapture(event.pointerId)
            const point = pointInElement(event)
            onSnipStart(pageNumber, point.x, point.y)
          }}
          onPointerMove={(event) => {
            const point = pointInElement(event)
            onSnipMove(pageNumber, point.x, point.y)
          }}
          onPointerUp={(event) => {
            const point = pointInElement(event)
            onSnipEnd(pageNumber, point.x, point.y)
          }}
          onPointerCancel={onSnipCancel}
          aria-label={`在第 ${pageNumber} 页框选区域`}
        >
          {snipSelection ? (
            <span
              className="pointer-events-none absolute border border-accent bg-accent/10"
              style={{
                left: `${snipSelection[0] * 100}%`,
                top: `${snipSelection[1] * 100}%`,
                width: `${(snipSelection[2] - snipSelection[0]) * 100}%`,
                height: `${(snipSelection[3] - snipSelection[1]) * 100}%`,
              }}
              aria-hidden="true"
            />
          ) : null}
        </div>
      ) : null}
    </div>
  )
})

interface PageCanvasProps {
  pdf: PDFDocumentProxy
  pageNumber: number
  displayWidth: number
  displayHeight: number
}

function PageCanvas({
  pdf,
  pageNumber,
  displayWidth,
  displayHeight,
}: PageCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [rendering, setRendering] = useState(true)
  const [renderError, setRenderError] = useState(false)

  useEffect(() => {
    let cancelled = false
    let renderTask: { cancel: () => void } | null = null
    const canvas = canvasRef.current

    if (!canvas) {
      return
    }

    setRendering(true)
    setRenderError(false)

    const render = async () => {
      try {
        const page = await pdf.getPage(pageNumber)
        if (cancelled) {
          return
        }

        const baseViewport = page.getViewport({ scale: 1 })
        const dpr = Math.min(window.devicePixelRatio || 1, 2)
        const viewport = page.getViewport({
          scale: (displayWidth / baseViewport.width) * dpr,
        })
        canvas.width = Math.max(1, Math.floor(viewport.width))
        canvas.height = Math.max(1, Math.floor(viewport.height))

        const task = page.render({
          canvas,
          viewport,
          background: '#ffffff',
        })
        renderTask = task
        await task.promise
        if (!cancelled) {
          setRendering(false)
        }
      } catch (error) {
        if (cancelled) {
          return
        }
        if ((error as { name?: string }).name === 'RenderingCancelledException') {
          return
        }
        setRenderError(true)
        setRendering(false)
      }
    }

    void render()

    return () => {
      cancelled = true
      renderTask?.cancel()
      // Drop the backing bitmap now instead of waiting for the GC: a long
      // document must not accumulate one canvas per visited page.
      const element = canvasRef.current
      if (element) {
        element.width = 0
        element.height = 0
      }
    }
  }, [pdf, pageNumber, displayWidth, displayHeight])

  return (
    <>
      <canvas
        ref={canvasRef}
        role="img"
        data-rendered={rendering || renderError ? 'false' : 'true'}
        aria-label={`第 ${pageNumber} 页 PDF`}
        className="block h-full w-full"
      />
      {rendering ? (
        <div className="absolute inset-0 z-10 flex items-center justify-center">
          <Loader2
            size={18}
            className="animate-spin text-[#B3B3AE]"
            aria-hidden="true"
          />
        </div>
      ) : null}
      {renderError ? (
        <div className="absolute inset-0 z-10 flex items-center justify-center bg-white px-6 text-center">
          <p className="text-[12px] text-[#9B2C2C]">
            第 {pageNumber} 页渲染失败
          </p>
        </div>
      ) : null}
    </>
  )
}
