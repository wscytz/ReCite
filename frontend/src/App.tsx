import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'
import { Loader2, X } from 'lucide-react'
import {
  deleteDocument,
  fetchChunk,
  fetchReviewSummary,
  fetchStatus,
  listDocuments,
  reparseDocument,
  uploadDocument,
} from './lib/api'
import { firstChunkIdOnPage, parseReaderLink } from './lib/deeplink'
import type { ReaderLink } from './lib/deeplink'
import {
  loadApiSettings,
  loadLastDocumentId,
  saveApiSettings,
  saveLastDocumentId,
} from './lib/settings'
import { ChatPanel } from './components/ChatPanel'
import { PdfViewer } from './components/PdfViewer'

// The EPUB engine (foliate-js + zip) loads only for EPUB documents.
const EpubViewer = lazy(() =>
  import('./components/EpubViewer').then((module) => ({ default: module.EpubViewer })),
)
// React Flow and ELK are only needed when the whiteboard opens.
const BoardDialog = lazy(() =>
  import('./components/BoardDialog').then((module) => ({ default: module.BoardDialog })),
)
const PodcastDialog = lazy(() =>
  import('./components/PodcastDialog').then((module) => ({ default: module.PodcastDialog })),
)
import { SettingsDialog } from './components/SettingsDialog'
import { SearchDialog } from './components/SearchDialog'
import { TopBar } from './components/TopBar'
import { UploadScreen } from './components/UploadScreen'
import { ReviewDialog } from './components/ReviewDialog'
import { ZoteroDialog } from './components/ZoteroDialog'
import { buildBoardSeed } from './lib/board'
import type {
  ApiSettings,
  BoardSeed,
  ChatMessage as ChatMessageType,
  Chunk,
  DocumentMeta,
  HighlightTarget,
  MaterialKind,
  SnipAttachment,
} from './types'

const MAX_FILE_BYTES = 60 * 1024 * 1024

export default function App() {
  const [settings, setSettings] = useState<ApiSettings>(() => loadApiSettings())
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [documents, setDocuments] = useState<DocumentMeta[]>([])
  const [activeDocumentId, setActiveDocumentId] = useState<string | null>(null)
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<Set<string>>(
    () => new Set(),
  )
  const [booting, setBooting] = useState(true)
  const [busy, setBusy] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [workerAlive, setWorkerAlive] = useState(true)
  const [highlight, setHighlight] = useState<HighlightTarget | null>(null)
  const [snip, setSnip] = useState<SnipAttachment | null>(null)
  const [reviewOpen, setReviewOpen] = useState(false)
  const [reviewBadge, setReviewBadge] = useState(0)
  const [boardOpen, setBoardOpen] = useState(false)
  const [boardSeed, setBoardSeed] = useState<BoardSeed | null>(null)
  const [podcastOpen, setPodcastOpen] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const [zoteroOpen, setZoteroOpen] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const pendingUploadKind = useRef<MaterialKind>('textbook')
  const highlightNonce = useRef(0)
  const knownDocumentIdsRef = useRef<Set<string>>(new Set())
  // A deep link (?doc=&chunk=&page=) is read once at start and consumed as
  // soon as the library has loaded, so a reload does not jump again.
  const pendingLink = useRef<ReaderLink | null>(parseReaderLink(window.location.search))

  const activeDocument =
    documents.find((document) => document.id === activeDocumentId) ?? null

  useEffect(() => {
    let cancelled = false

    listDocuments()
      .then((availableDocuments) => {
        if (cancelled) {
          return
        }
        setDocuments(availableDocuments)
        knownDocumentIdsRef.current = new Set(availableDocuments.map((document) => document.id))
        if (availableDocuments.length > 0) {
          const lastDocumentId = loadLastDocumentId()
          const linkedDocumentId = pendingLink.current?.docId
          const initialDocument =
            availableDocuments.find((document) => document.id === linkedDocumentId) ??
            availableDocuments.find((document) => document.id === lastDocumentId) ??
            availableDocuments[0]
          setActiveDocumentId(initialDocument.id)
          setSelectedDocumentIds(
            new Set(
              availableDocuments
                .filter((document) => document.status !== 'failed')
                .map((document) => document.id),
            ),
          )
          saveLastDocumentId(initialDocument.id)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setNotice('无法读取资料列表，请确认后端已启动。')
        }
      })
      .finally(() => {
        if (!cancelled) {
          setBooting(false)
        }
      })

    return () => {
      cancelled = true
    }
  }, [])

  const hasPending = documents.some((document) =>
    ['queued', 'parsing', 'indexing'].includes(document.status),
  )

  useEffect(() => {
    let cancelled = false

    const refresh = async () => {
      try {
        const [availableDocuments, status] = await Promise.all([listDocuments(), fetchStatus()])
        if (cancelled) {
          return
        }
        const byId = new Map(availableDocuments.map((document) => [document.id, document]))
        const previouslyKnown = knownDocumentIdsRef.current
        const newlyAdded = availableDocuments.filter(
          (document) => !previouslyKnown.has(document.id) && document.status !== 'failed',
        )
        knownDocumentIdsRef.current = new Set(availableDocuments.map((document) => document.id))

        setDocuments(availableDocuments)
        setWorkerAlive(status.worker_alive)
        setSelectedDocumentIds((current) => {
          const next = new Set(
            [...current].filter((id) => {
              const doc = byId.get(id)
              return doc !== undefined && doc.status !== 'failed'
            }),
          )
          // Only genuinely newly appeared documents start selected; never
          // override a user's deliberate empty selection.
          for (const document of newlyAdded) {
            next.add(document.id)
          }
          return next
        })
        setActiveDocumentId((current) => {
          if (current && availableDocuments.some((document) => document.id === current)) {
            return current
          }
          return availableDocuments[0]?.id ?? null
        })
      } catch {
        if (!cancelled) {
          setWorkerAlive(false)
        }
      }
    }

    const interval = window.setInterval(() => {
      void refresh()
    }, hasPending ? 1500 : 5000)
    void refresh()
    return () => {
      cancelled = true
      window.clearInterval(interval)
    }
  }, [hasPending])

  const openFilePicker = (kind: MaterialKind = 'textbook') => {
    if (busy) {
      return
    }
    pendingUploadKind.current = kind
    setUploadError(null)
    fileInputRef.current?.click()
  }

  const handleFile = async (file: File, kind: MaterialKind) => {
    if (busy) {
      return
    }

    setUploadError(null)
    setNotice(null)

    const lowerName = file.name.toLowerCase()
    const looksSupported =
      file.type === 'application/pdf' ||
      file.type === 'application/epub+zip' ||
      lowerName.endsWith('.pdf') ||
      lowerName.endsWith('.epub')
    if (!looksSupported) {
      const message = '请选择 PDF 或 EPUB 文件。'
      if (activeDocument) {
        setNotice(message)
      } else {
        setUploadError(message)
      }
      return
    }

    if (file.size > MAX_FILE_BYTES) {
      const message = '文件不能超过 60 MB。'
      if (activeDocument) {
        setNotice(message)
      } else {
        setUploadError(message)
      }
      return
    }

    setBusy(true)
    try {
      const meta = await uploadDocument(file, kind)
      knownDocumentIdsRef.current.add(meta.id)
      setDocuments((current) => [
        meta,
        ...current.filter((document) => document.id !== meta.id),
      ])
      setSelectedDocumentIds((current) => {
        const next = new Set(current)
        next.add(meta.id)
        return next
      })
      setActiveDocumentId(meta.id)
      setHighlight(null)
      saveLastDocumentId(meta.id)
    } catch (error) {
      const message =
        error instanceof Error && error.message
          ? error.message
          : '上传失败，请重试。'
      if (activeDocument) {
        setNotice(message)
      } else {
        setUploadError(message)
      }
    } finally {
      setBusy(false)
    }
  }

  const handleFileInput = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.item(0) ?? null
    event.target.value = ''
    if (file) {
      void handleFile(file, pendingUploadKind.current)
    }
  }

  const handleSaveSettings = (nextSettings: ApiSettings) => {
    setSettings(nextSettings)
    saveApiSettings(nextSettings)
    setSettingsOpen(false)
  }

  const handleSelectDocument = useCallback((docId: string) => {
    setActiveDocumentId(docId)
    saveLastDocumentId(docId)
    setHighlight(null)
  }, [])

  const handleZoteroImported = useCallback(
    (meta: DocumentMeta, alreadyImported: boolean) => {
      knownDocumentIdsRef.current.add(meta.id)
      setDocuments((current) => [
        meta,
        ...current.filter((document) => document.id !== meta.id),
      ])
      setSelectedDocumentIds((current) => {
        const next = new Set(current)
        next.add(meta.id)
        return next
      })
      setActiveDocumentId(meta.id)
      setHighlight(null)
      saveLastDocumentId(meta.id)
      if (alreadyImported) {
        setNotice(`《${meta.name}》已在资料库中，已为你切换打开。`)
      }
      setZoteroOpen(false)
    },
    [],
  )

  const handleAutoImported = useCallback((arrived: DocumentMeta[]) => {
    // Brought in by the Zotero auto-import: add them to the library without
    // pulling the reader away from what it is showing.
    for (const document of arrived) {
      knownDocumentIdsRef.current.add(document.id)
    }
    setDocuments((current) => [
      ...arrived.filter((document) => !current.some((entry) => entry.id === document.id)),
      ...current,
    ])
    setSelectedDocumentIds((current) => {
      const next = new Set(current)
      for (const document of arrived) {
        next.add(document.id)
      }
      return next
    })
  }, [])

  // Say so once when an auto-imported document shows up, including the ones
  // the background check finds while this dialog is closed.
  const knownDocumentIds = useRef<Set<string> | null>(null)
  useEffect(() => {
    if (booting) {
      return
    }
    if (knownDocumentIds.current === null) {
      knownDocumentIds.current = new Set(documents.map((document) => document.id))
      return
    }
    const known = knownDocumentIds.current
    const arrived = documents.filter(
      (document) => !known.has(document.id) && document.external_source?.auto === true,
    )
    knownDocumentIds.current = new Set(documents.map((document) => document.id))
    if (arrived.length === 1) {
      setNotice(`已从 Zotero 自动导入《${arrived[0].name}》，正在解析。`)
    } else if (arrived.length > 1) {
      setNotice(`已从 Zotero 自动导入 ${arrived.length} 篇文献，正在解析。`)
    }
  }, [booting, documents])

  const handleToggleDocument = useCallback((docId: string) => {
    setSelectedDocumentIds((current) => {
      const next = new Set(current)
      if (next.has(docId)) {
        next.delete(docId)
      } else {
        next.add(docId)
      }
      return next
    })
  }, [])

  const handleJump = useCallback(
    (chunk: Chunk) => {
      const targetDocument = documents.find(
        (document) => document.id === chunk.doc_id,
      )
      if (!targetDocument) {
        setNotice('这条引用所属的资料已不在资料库中。')
        return
      }

      highlightNonce.current += 1
      setActiveDocumentId(targetDocument.id)
      saveLastDocumentId(targetDocument.id)
      setHighlight({
        chunk,
        nonce: highlightNonce.current,
        kind: targetDocument.kind,
      })
    },
    [documents],
  )

  useEffect(() => {
    const link = pendingLink.current
    if (!link || booting || documents.length === 0) {
      return
    }
    pendingLink.current = null
    window.history.replaceState(window.history.state, '', window.location.pathname)

    if (!documents.some((document) => document.id === link.docId)) {
      setNotice('这条链接指向的资料已不在资料库中。')
      return
    }
    // The document itself is opened on first load; a chunk or page narrows it
    // down through the same highlight path a citation uses.
    const chunkId =
      link.chunkId ?? (link.page ? firstChunkIdOnPage(link.docId, link.page) : null)
    if (!chunkId) {
      return
    }
    void fetchChunk(chunkId)
      .then(handleJump)
      .catch(() => {
        // The page stays open; there is just nothing on it to highlight.
      })
  }, [booting, documents, handleJump])

  const handleOpenBoard = useCallback(() => {
    setBoardSeed(null)
    setBoardOpen(true)
  }, [])

  const handleAddToBoard = useCallback((message: ChatMessageType) => {
    setBoardSeed(buildBoardSeed(message))
    setBoardOpen(true)
  }, [])

  const handleDeleteDocument = useCallback(async (docId: string) => {
    try {
      await deleteDocument(docId)
      knownDocumentIdsRef.current.delete(docId)
      setDocuments((current) => current.filter((document) => document.id !== docId))
      setSelectedDocumentIds((current) => {
        const next = new Set(current)
        next.delete(docId)
        return next
      })
      setHighlight((current) => (current?.chunk.doc_id === docId ? null : current))
      setActiveDocumentId((current) => (current === docId ? null : current))
    } catch (error) {
      setNotice(error instanceof Error && error.message ? error.message : '删除失败，请重试。')
    }
  }, [])

  const handleReparseDocument = useCallback(async (docId: string) => {
    try {
      const meta = await reparseDocument(docId)
      setDocuments((current) =>
        current.map((document) => (document.id === docId ? meta : document)),
      )
    } catch (error) {
      setNotice(error instanceof Error && error.message ? error.message : '重新解析失败。')
    }
  }, [])

  const refreshReviewBadge = useCallback(() => {
    fetchReviewSummary()
      .then((summary) => {
        setReviewBadge(summary.pending_cards + summary.due_cards)
      })
      .catch(() => {
        // The review panel shows its own error; the badge can stay quiet.
      })
  }, [])

  useEffect(() => {
    refreshReviewBadge()
    const timer = window.setInterval(refreshReviewBadge, 60_000)
    const onChange = () => refreshReviewBadge()
    window.addEventListener('review-cards-changed', onChange)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('review-cards-changed', onChange)
    }
  }, [refreshReviewBadge])

  const handleSnip = useCallback((attachment: SnipAttachment) => {
    setSnip(attachment)
  }, [])

  const handleClearSnip = useCallback(() => {
    setSnip(null)
  }, [])

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setSearchOpen((current) => !current)
        return
      }
      if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) {
        return
      }
      if (event.key !== '/') {
        return
      }
      if (window.document.querySelector('[role="dialog"]')) {
        return
      }
      const target = event.target
      if (
        target instanceof HTMLElement &&
        target.closest('input, textarea, select, [contenteditable="true"]')
      ) {
        return
      }
      if (documents.length > 0) {
        event.preventDefault()
        setSearchOpen(true)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [documents.length])

  return (
    <div className="flex h-[100dvh] flex-col overflow-hidden bg-paper">
      <TopBar
        onOpenSearch={() => setSearchOpen(true)}
        onOpenSettings={() => setSettingsOpen(true)}
        onOpenReview={() => setReviewOpen(true)}
        onOpenBoard={handleOpenBoard}
        onOpenPodcast={() => setPodcastOpen(true)}
        reviewBadge={reviewBadge}
      />

      {!workerAlive ? (
        <div
          role="status"
          className="shrink-0 border-b border-[#EBD9C4] bg-[#FFFBF3] px-4 py-2 text-[12px] leading-5 text-[#8A5B18]"
        >
          解析 Worker 未运行：上传的资料不会开始解析。请用 ./start.sh 或 ./dev.sh 启动。
        </div>
      ) : null}

      {notice ? (
        <div
          role="alert"
          className="flex shrink-0 items-start justify-between gap-3 border-b border-[#EBD0D0] bg-[#FFF8F8] px-4 py-2.5 text-[12px] leading-5 text-[#913737]"
        >
          <span className="min-w-0 break-words">{notice}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="关闭提示"
            className="-mr-1 -mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded text-[#913737]/70 transition-colors hover:bg-[#F7E8E8] hover:text-[#913737]"
          >
            <X size={13} aria-hidden="true" />
          </button>
        </div>
      ) : null}

      {booting ? (
        <main className="flex min-h-0 flex-1 items-center justify-center gap-2.5">
          <Loader2 size={18} className="animate-spin text-[#8B8B86]" aria-hidden="true" />
          <span className="text-[12.5px] text-muted">正在读取资料库…</span>
        </main>
      ) : activeDocument ? (
        <main className="flex min-h-0 flex-1">
          <section className="flex min-w-0 flex-1 flex-col border-r border-line bg-[#F2F2EF]">
            {activeDocument.format === 'epub' ? (
              <Suspense
                fallback={
                  <div className="flex h-full items-center justify-center gap-2.5">
                    <Loader2 size={18} className="animate-spin text-[#8B8B86]" aria-hidden="true" />
                    <span className="text-[12.5px] text-muted">正在加载 EPUB 阅读器…</span>
                  </div>
                }
              >
                <EpubViewer
                  document={activeDocument}
                  documents={documents}
                  selectedDocumentIds={selectedDocumentIds}
                  busy={busy}
                  highlight={highlight}
                  onSelectDocument={handleSelectDocument}
                  onToggleDocument={handleToggleDocument}
                  onRequestAdd={openFilePicker}
                  onRequestZotero={() => setZoteroOpen(true)}
                  onJump={handleJump}
                  onNotice={setNotice}
                  onDeleteDocument={handleDeleteDocument}
                  onReparseDocument={handleReparseDocument}
                />
              </Suspense>
            ) : (
              <PdfViewer
                document={activeDocument}
                documents={documents}
                selectedDocumentIds={selectedDocumentIds}
                busy={busy}
                highlight={highlight}
                onSelectDocument={handleSelectDocument}
                onToggleDocument={handleToggleDocument}
                onRequestAdd={openFilePicker}
                onRequestZotero={() => setZoteroOpen(true)}
                onJump={handleJump}
                onSnip={handleSnip}
                onNotice={setNotice}
                onDeleteDocument={handleDeleteDocument}
                onReparseDocument={handleReparseDocument}
              />
            )}
          </section>
          <aside className="flex w-[38%] min-w-[360px] max-w-[520px] shrink-0 flex-col bg-white">
            <ChatPanel
              documents={documents}
              selectedDocumentIds={selectedDocumentIds}
              settings={settings}
              snip={snip}
              activeChunkId={highlight?.chunk.id ?? null}
              onClearSnip={handleClearSnip}
              onJump={handleJump}
              onAddToBoard={handleAddToBoard}
            />
          </aside>
        </main>
      ) : (
        <UploadScreen
          busy={busy}
          error={uploadError}
          onSelectFile={(kind) => openFilePicker(kind)}
          onDropFile={(file, kind) => {
            void handleFile(file, kind)
          }}
          onRequestZotero={() => setZoteroOpen(true)}
        />
      )}

      <input
        ref={fileInputRef}
        type="file"
        accept="application/pdf,.pdf,application/epub+zip,.epub"
        className="hidden"
        onChange={handleFileInput}
      />

      {settingsOpen ? (
        <SettingsDialog
          initial={settings}
          onSave={handleSaveSettings}
          onClose={() => setSettingsOpen(false)}
        />
      ) : null}

      {boardOpen ? (
        <Suspense fallback={null}>
          <BoardDialog
            open
            seed={boardSeed}
            onClose={() => {
              setBoardOpen(false)
              setBoardSeed(null)
            }}
            onSeedConsumed={() => setBoardSeed(null)}
            onJump={handleJump}
          />
        </Suspense>
      ) : null}

      {podcastOpen ? (
        <Suspense fallback={null}>
          <PodcastDialog
            open
            documents={documents}
            onClose={() => setPodcastOpen(false)}
          />
        </Suspense>
      ) : null}

      <ReviewDialog
        open={reviewOpen}
        onClose={() => setReviewOpen(false)}
        onChanged={refreshReviewBadge}
        onJump={handleJump}
      />

      <SearchDialog
        open={searchOpen}
        documents={documents}
        activeDocument={activeDocument}
        selectedDocumentIds={selectedDocumentIds}
        onClose={() => setSearchOpen(false)}
        onJump={handleJump}
      />

      <ZoteroDialog
        open={zoteroOpen}
        onClose={() => setZoteroOpen(false)}
        onImported={handleZoteroImported}
        onAutoImported={handleAutoImported}
        onOpenDocument={handleSelectDocument}
      />
    </div>
  )
}
