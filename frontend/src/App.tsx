import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'
import { Loader2, X } from 'lucide-react'
import { listDocuments, uploadDocument } from './lib/api'
import {
  loadApiSettings,
  loadLastDocumentId,
  saveApiSettings,
  saveLastDocumentId,
} from './lib/settings'
import { ChatPanel } from './components/ChatPanel'
import { PdfViewer } from './components/PdfViewer'
import { SettingsDialog } from './components/SettingsDialog'
import { TopBar } from './components/TopBar'
import { UploadScreen } from './components/UploadScreen'
import type {
  ApiSettings,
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
  const [highlight, setHighlight] = useState<HighlightTarget | null>(null)
  const [snip, setSnip] = useState<SnipAttachment | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const pendingUploadKind = useRef<MaterialKind>('textbook')
  const highlightNonce = useRef(0)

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
        if (availableDocuments.length > 0) {
          const lastDocumentId = loadLastDocumentId()
          const initialDocument =
            availableDocuments.find((document) => document.id === lastDocumentId) ??
            availableDocuments[0]
          setActiveDocumentId(initialDocument.id)
          setSelectedDocumentIds(
            new Set(availableDocuments.map((document) => document.id)),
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

    const looksLikePdf =
      file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')
    if (!looksLikePdf) {
      const message = '请选择 PDF 文件。'
      if (activeDocument) {
        setNotice(message)
      } else {
        setUploadError(message)
      }
      return
    }

    if (file.size > MAX_FILE_BYTES) {
      const message = 'PDF 不能超过 60 MB。'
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

  const handleSnip = useCallback((attachment: SnipAttachment) => {
    setSnip(attachment)
  }, [])

  const handleClearSnip = useCallback(() => {
    setSnip(null)
  }, [])

  return (
    <div className="flex h-[100dvh] flex-col overflow-hidden bg-paper">
      <TopBar onOpenSettings={() => setSettingsOpen(true)} />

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
            <PdfViewer
              document={activeDocument}
              documents={documents}
              selectedDocumentIds={selectedDocumentIds}
              busy={busy}
              highlight={highlight}
              onSelectDocument={handleSelectDocument}
              onToggleDocument={handleToggleDocument}
              onRequestAdd={openFilePicker}
              onSnip={handleSnip}
              onNotice={setNotice}
            />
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
        />
      )}

      <input
        ref={fileInputRef}
        type="file"
        accept="application/pdf,.pdf"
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
    </div>
  )
}
