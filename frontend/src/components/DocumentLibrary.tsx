import { useEffect, useRef, useState } from 'react'
import { AlertCircle, BookMarked, ChevronDown, Loader2, Plus, RotateCw, Trash2 } from 'lucide-react'
import { MATERIAL_KIND_OPTIONS, MATERIAL_META } from '../lib/material'
import type { DocumentMeta, MaterialKind } from '../types'

interface DocumentLibraryProps {
  activeDocument: DocumentMeta
  documents: DocumentMeta[]
  selectedDocumentIds: ReadonlySet<string>
  busy: boolean
  onSelectDocument: (docId: string) => void
  onToggleDocument: (docId: string) => void
  onRequestAdd: (kind: MaterialKind) => void
  onRequestZotero?: () => void
  onDeleteDocument?: (docId: string) => void
  onReparseDocument?: (docId: string) => void
}

const PENDING_STATUSES = new Set(['queued', 'parsing', 'indexing'])

export function DocumentLibrary({
  activeDocument,
  documents,
  selectedDocumentIds,
  busy,
  onSelectDocument,
  onToggleDocument,
  onRequestAdd,
  onRequestZotero,
  onDeleteDocument,
  onReparseDocument,
}: DocumentLibraryProps) {
  const [open, setOpen] = useState(false)
  const [pendingDelete, setPendingDelete] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const activeMeta = MATERIAL_META[activeDocument.kind] ?? MATERIAL_META.textbook
  const selectedCount = documents.reduce(
    (count, document) =>
      count + (selectedDocumentIds.has(document.id) && document.status !== 'failed' ? 1 : 0),
    0,
  )

  useEffect(() => {
    setOpen(false)
    setPendingDelete(null)
  }, [activeDocument.id])

  useEffect(() => {
    if (!open) {
      return
    }

    const handlePointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false)
        setPendingDelete(null)
      }
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false)
        setPendingDelete(null)
      }
    }

    document.addEventListener('pointerdown', handlePointerDown, true)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown, true)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

  useEffect(() => {
    if (!pendingDelete) {
      return
    }
    const timer = window.setTimeout(() => setPendingDelete(null), 3000)
    return () => window.clearTimeout(timer)
  }, [pendingDelete])

  const addDocument = (kind: MaterialKind) => {
    setOpen(false)
    onRequestAdd(kind)
  }

  return (
    <div ref={rootRef} className="relative min-w-0 flex-1">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="dialog"
        aria-expanded={open}
        title="管理资料"
        className="-ml-1 flex h-8 w-full min-w-0 items-center gap-2 rounded-md px-1.5 text-left transition-colors hover:bg-[#F5F5F2]"
      >
        {busy ? (
          <Loader2 size={12} className="shrink-0 animate-spin text-muted" aria-hidden="true" />
        ) : (
          <span
            className="h-1.5 w-1.5 shrink-0 rounded-full"
            style={{ backgroundColor: activeMeta.color }}
            aria-hidden="true"
          />
        )}
        <span className="truncate text-[12.5px] text-[#3D3D3D]" title={activeDocument.name}>
          {activeDocument.name}
        </span>
        <span
          className="shrink-0 font-mono text-[9.5px]"
          style={{ color: activeMeta.color }}
        >
          {activeMeta.shortLabel}
        </span>
        {PENDING_STATUSES.has(activeDocument.status) ? (
          <span className="shrink-0 font-mono text-[9.5px] text-[#8A5B18]">解析中</span>
        ) : null}
        {activeDocument.status === 'failed' ? (
          <span className="shrink-0 font-mono text-[9.5px] text-[#9B2C2C]">解析失败</span>
        ) : null}
        <ChevronDown
          size={12}
          className={`shrink-0 text-[#9A9A95] transition-transform ${open ? 'rotate-180' : ''}`}
          aria-hidden="true"
        />
      </button>

      {open ? (
        <div
          role="dialog"
          aria-label="资料库"
          className="menu-enter absolute left-0 top-[calc(100%+7px)] z-50 w-[420px] max-w-[calc(100vw-32px)] overflow-hidden rounded-lg border border-[#DDDDD8] bg-white shadow-[0_18px_54px_rgba(20,20,20,0.16)]"
        >
          <div className="flex items-center justify-between px-3.5 pb-2 pt-3">
            <span className="text-[12px] font-semibold text-ink">资料库</span>
            <span className="font-mono text-[10px] tabular-nums text-[#6F6F6A]">
              {selectedCount}/{documents.length} 纳入问答
            </span>
          </div>

          <div className="max-h-[360px] overflow-y-auto px-2 pb-2">
            {MATERIAL_KIND_OPTIONS.map((kind) => {
              const group = documents.filter((document) => document.kind === kind)
              if (group.length === 0) {
                return null
              }
              const meta = MATERIAL_META[kind]
              return (
                <section key={kind} className="mb-1.5 last:mb-0">
                  <div className="flex items-center gap-1.5 px-1.5 pb-1 pt-1.5">
                    <span
                      className="h-1.5 w-1.5 rounded-full"
                      style={{ backgroundColor: meta.color }}
                      aria-hidden="true"
                    />
                    <span className="text-[10.5px] font-medium text-[#5B5B56]">
                      {meta.label}
                    </span>
                    <span className="font-mono text-[9.5px] text-[#9A9A95]">
                      {group.length}
                    </span>
                  </div>

                  {group.map((document) => {
                    const active = document.id === activeDocument.id
                    const selected = selectedDocumentIds.has(document.id)
                    const pending = PENDING_STATUSES.has(document.status)
                    const failed = document.status === 'failed'
                    return (
                      <div
                        key={document.id}
                        className={`relative flex items-center gap-2 rounded-md px-2 py-1.5 transition-colors ${
                          active ? 'bg-[#F2F2EE]' : 'hover:bg-[#F8F8F6]'
                        }`}
                      >
                        {active ? (
                          <span
                            className="absolute bottom-1.5 left-0 top-1.5 w-[2px] rounded-full"
                            style={{ backgroundColor: meta.color }}
                            aria-hidden="true"
                          />
                        ) : null}
                        <input
                          type="checkbox"
                          checked={selected}
                          disabled={document.status !== 'ready'}
                          onChange={() => onToggleDocument(document.id)}
                          aria-label={`将 ${document.name} 纳入问答检索`}
                          style={{ accentColor: meta.color }}
                          className="h-3.5 w-3.5 shrink-0 cursor-pointer rounded-[3px] disabled:cursor-not-allowed disabled:opacity-40"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            onSelectDocument(document.id)
                            setOpen(false)
                          }}
                          aria-current={active ? 'true' : undefined}
                          className="flex min-w-0 flex-1 items-center justify-between gap-3 text-left"
                          title={failed && document.error ? document.error : document.name}
                        >
                          <span className="flex min-w-0 items-center gap-1.5">
                            <span
                              className={`truncate text-[11.5px] ${
                                active ? 'font-medium text-ink' : 'text-[#454540]'
                              }`}
                            >
                              {document.name}
                            </span>
                            <span className="shrink-0 rounded border border-line px-1 font-mono text-[8.5px] uppercase text-[#8C8C87]">
                              {document.format}
                            </span>
                          </span>
                          <span className="flex shrink-0 items-center gap-1.5 font-mono text-[9.5px] tabular-nums text-[#8C8C87]">
                            {pending ? (
                              <span className="inline-flex items-center gap-1 text-[#8A5B18]">
                                <Loader2 size={9} className="animate-spin" aria-hidden="true" />
                                解析中
                              </span>
                            ) : null}
                            {failed ? (
                              <span
                                className="inline-flex items-center gap-1 text-[#9B2C2C]"
                                title={document.error ?? undefined}
                              >
                                <AlertCircle size={9} aria-hidden="true" />
                                失败
                              </span>
                            ) : null}
                            {document.status === 'ready'
                              ? `${document.pages} ${document.format === 'md' ? '节' : '页'}`
                              : null}
                          </span>
                        </button>

                        {failed && onReparseDocument ? (
                          <button
                            type="button"
                            onClick={() => onReparseDocument(document.id)}
                            aria-label={`重新解析 ${document.name}`}
                            title="重新解析"
                            className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-[#8A5B18] transition-colors hover:bg-[#F7F1E6]"
                          >
                            <RotateCw size={11} aria-hidden="true" />
                          </button>
                        ) : null}

                        {onDeleteDocument ? (
                          <button
                            type="button"
                            onClick={() => {
                              if (pendingDelete === document.id) {
                                setPendingDelete(null)
                                onDeleteDocument(document.id)
                              } else {
                                setPendingDelete(document.id)
                              }
                            }}
                            aria-label={
                              pendingDelete === document.id
                                ? `确认删除 ${document.name}`
                                : `删除 ${document.name}`
                            }
                            title={
                              pendingDelete === document.id
                                ? '再次点击确认删除（原始文件也会删除）'
                                : '删除资料'
                            }
                            className={`flex h-6 shrink-0 items-center justify-center rounded transition-colors ${
                              pendingDelete === document.id
                                ? 'gap-1 bg-[#F7E8E8] px-1.5 text-[10px] text-[#9B2C2C]'
                                : 'w-6 text-[#9A9A95] hover:bg-[#F5F5F2] hover:text-[#9B2C2C]'
                            }`}
                          >
                            <Trash2 size={11} aria-hidden="true" />
                            {pendingDelete === document.id ? '确认' : null}
                          </button>
                        ) : null}
                      </div>
                    )
                  })}
                </section>
              )
            })}
          </div>

          <div className="space-y-2 border-t border-line bg-[#FCFCFA] p-2.5">
            <div className="grid grid-cols-2 gap-2">
              {MATERIAL_KIND_OPTIONS.map((kind) => {
                const meta = MATERIAL_META[kind]
                return (
                  <button
                    key={kind}
                    type="button"
                    disabled={busy}
                    onClick={() => addDocument(kind)}
                    className="flex h-8 items-center justify-center gap-1.5 rounded-md border border-line bg-white text-[11px] text-[#3D3D3D] transition-colors hover:border-[#CFCFCB] hover:bg-[#F9F9F7] disabled:cursor-wait disabled:opacity-55"
                  >
                    <Plus
                      size={11}
                      style={{ color: meta.color }}
                      aria-hidden="true"
                    />
                    <span>添加{meta.shortLabel === '资料' ? '现实资料' : '课本'}</span>
                  </button>
                )
              })}
            </div>
            {onRequestZotero ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setOpen(false)
                  onRequestZotero()
                }}
                className="flex h-7 w-full items-center justify-center gap-1.5 rounded-md border border-line bg-white text-[11px] text-[#4A4A4A] transition-colors hover:border-[#CFCFCB] hover:bg-[#F9F9F7] disabled:opacity-55"
              >
                <BookMarked size={11} aria-hidden="true" />
                <span>从本机 Zotero 导入…</span>
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  )
}
