import { useEffect, useRef, useState } from 'react'
import { ChevronDown, Loader2, Plus } from 'lucide-react'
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
}

export function DocumentLibrary({
  activeDocument,
  documents,
  selectedDocumentIds,
  busy,
  onSelectDocument,
  onToggleDocument,
  onRequestAdd,
}: DocumentLibraryProps) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const activeMeta = MATERIAL_META[activeDocument.kind] ?? MATERIAL_META.textbook
  const selectedCount = documents.reduce(
    (count, document) =>
      count + (selectedDocumentIds.has(document.id) ? 1 : 0),
    0,
  )

  useEffect(() => {
    setOpen(false)
  }, [activeDocument.id])

  useEffect(() => {
    if (!open) {
      return
    }

    const handlePointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false)
      }
    }

    document.addEventListener('pointerdown', handlePointerDown, true)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown, true)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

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
          className="menu-enter absolute left-0 top-[calc(100%+7px)] z-50 w-[372px] max-w-[calc(100vw-32px)] overflow-hidden rounded-lg border border-[#DDDDD8] bg-white shadow-[0_18px_54px_rgba(20,20,20,0.16)]"
        >
          <div className="flex items-center justify-between px-3.5 pb-2 pt-3">
            <span className="text-[12px] font-semibold text-ink">资料库</span>
            <span className="font-mono text-[10px] tabular-nums text-[#6F6F6A]">
              {selectedCount}/{documents.length} 纳入问答
            </span>
          </div>

          <div className="max-h-[318px] overflow-y-auto px-2 pb-2">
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
                          onChange={() => onToggleDocument(document.id)}
                          aria-label={`将 ${document.name} 纳入问答检索`}
                          style={{ accentColor: meta.color }}
                          className="h-3.5 w-3.5 shrink-0 cursor-pointer rounded-[3px]"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            onSelectDocument(document.id)
                            setOpen(false)
                          }}
                          aria-current={active ? 'true' : undefined}
                          className="flex min-w-0 flex-1 items-center justify-between gap-3 text-left"
                          title={document.name}
                        >
                          <span
                            className={`truncate text-[11.5px] ${
                              active ? 'font-medium text-ink' : 'text-[#454540]'
                            }`}
                          >
                            {document.name}
                          </span>
                          <span className="shrink-0 font-mono text-[9.5px] tabular-nums text-[#8C8C87]">
                            {document.pages} 页
                          </span>
                        </button>
                      </div>
                    )
                  })}
                </section>
              )
            })}
          </div>

          <div className="grid grid-cols-2 gap-2 border-t border-line bg-[#FCFCFA] p-2.5">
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
        </div>
      ) : null}
    </div>
  )
}
