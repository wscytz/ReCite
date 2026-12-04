import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Bookmark,
  Check,
  GraduationCap,
  Loader2,
  Pencil,
  Plus,
  Trash2,
  X,
} from 'lucide-react'
import type { ParsedAnnotation } from '../lib/annotations'
import type { Chunk, DocumentMeta, HighlightTarget } from '../types'

interface AnnotationsPopoverProps {
  document: DocumentMeta
  annotations: ParsedAnnotation[]
  loading: boolean
  open: boolean
  activeHighlight: HighlightTarget | null
  selectedAnnotationId?: string | null
  onOpenChange: (open: boolean) => void
  onJumpAnnotation: (annotation: ParsedAnnotation) => void
  onSaveHighlight?: (chunk: Chunk) => Promise<void>
  onUpdateNote: (storageId: string, note: string) => Promise<void>
  onDeleteAnnotation: (storageId: string) => Promise<void>
  onAddCard: (annotation: ParsedAnnotation) => Promise<void>
}

export function AnnotationsPopover({
  document: activeDoc,
  annotations,
  loading,
  open,
  activeHighlight,
  selectedAnnotationId = null,
  onOpenChange,
  onJumpAnnotation,
  onSaveHighlight,
  onUpdateNote,
  onDeleteAnnotation,
  onAddCard,
}: AnnotationsPopoverProps) {
  const rootRef = useRef<HTMLDivElement>(null)
  const [filter, setFilter] = useState('')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [draftNote, setDraftNote] = useState('')
  const [savingId, setSavingId] = useState<string | null>(null)
  const [pendingDelete, setPendingDelete] = useState<string | null>(null)
  const [savingHighlight, setSavingHighlight] = useState(false)
  const [cardAddedId, setCardAddedId] = useState<string | null>(null)

  useEffect(() => {
    setFilter('')
    setEditingId(null)
    setPendingDelete(null)
    setCardAddedId(null)
  }, [activeDoc.id])

  useEffect(() => {
    if (!open) {
      return
    }
    const handlePointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        onOpenChange(false)
        setPendingDelete(null)
      }
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onOpenChange(false)
        setPendingDelete(null)
      }
    }
    window.document.addEventListener('pointerdown', handlePointerDown, true)
    window.document.addEventListener('keydown', handleKeyDown)
    return () => {
      window.document.removeEventListener('pointerdown', handlePointerDown, true)
      window.document.removeEventListener('keydown', handleKeyDown)
    }
  }, [onOpenChange, open])

  useEffect(() => {
    if (!pendingDelete) {
      return
    }
    const timer = window.setTimeout(() => setPendingDelete(null), 3000)
    return () => window.clearTimeout(timer)
  }, [pendingDelete])

  useEffect(() => {
    if (!cardAddedId) {
      return
    }
    const timer = window.setTimeout(() => setCardAddedId(null), 2200)
    return () => window.clearTimeout(timer)
  }, [cardAddedId])

  const filtered = useMemo(() => {
    const term = filter.trim().toLowerCase()
    if (!term) {
      return annotations
    }
    return annotations.filter(
      (item) =>
        item.quote.toLowerCase().includes(term) ||
        item.note.toLowerCase().includes(term) ||
        (item.page !== null && String(item.page).includes(term)),
    )
  }, [annotations, filter])

  const canSaveActiveHighlight = Boolean(
    onSaveHighlight &&
      activeHighlight &&
      activeHighlight.chunk.doc_id === activeDoc.id &&
      !activeHighlight.chunk.id.startsWith('ann_') &&
      (activeDoc.format === 'pdf'
        ? activeHighlight.chunk.page >= 1
        : Boolean(activeHighlight.chunk.cfi)),
  )

  const handleSaveNote = async (storageId: string) => {
    setSavingId(storageId)
    try {
      await onUpdateNote(storageId, draftNote)
      setEditingId(null)
    } finally {
      setSavingId(null)
    }
  }

  const handleDelete = async (storageId: string) => {
    if (pendingDelete !== storageId) {
      setPendingDelete(storageId)
      return
    }
    setSavingId(storageId)
    try {
      await onDeleteAnnotation(storageId)
      setPendingDelete(null)
    } finally {
      setSavingId(null)
    }
  }

  const handleAddCard = async (annotation: ParsedAnnotation) => {
    setSavingId(annotation.storageId)
    try {
      await onAddCard(annotation)
      setCardAddedId(annotation.storageId)
    } finally {
      setSavingId(null)
    }
  }

  const handleSaveCurrentCitation = async () => {
    if (!onSaveHighlight || !activeHighlight || savingHighlight) {
      return
    }
    setSavingHighlight(true)
    try {
      await onSaveHighlight(activeHighlight.chunk)
    } finally {
      setSavingHighlight(false)
    }
  }

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => onOpenChange(!open)}
        aria-haspopup="dialog"
        aria-expanded={open}
        title="已保存的标注与笔记"
        className={`flex h-7 items-center gap-1.5 rounded-md border px-2 text-[10px] transition-colors ${
          open
            ? 'border-[#C9A426]/60 bg-[#FEFCE8] text-[#854D0E]'
            : 'border-line bg-white text-[#4A4A4A] hover:border-[#CFCFCB] hover:bg-[#F9F9F7]'
        }`}
      >
        <Bookmark size={12} strokeWidth={1.9} aria-hidden="true" />
        <span>标注</span>
        {annotations.length > 0 ? (
          <span className="rounded-full bg-[#FEF08A] px-1.5 font-mono text-[9px] leading-4 text-[#854D0E]">
            {annotations.length}
          </span>
        ) : null}
      </button>

      {open ? (
        <div
          role="dialog"
          aria-label="文档标注列表"
          className="menu-enter absolute right-0 top-[calc(100%+7px)] z-50 flex max-h-[480px] w-[356px] flex-col overflow-hidden rounded-lg border border-[#DDDDD8] bg-white shadow-[0_18px_54px_rgba(20,20,20,0.16)]"
        >
          <div className="flex items-center justify-between border-b border-line px-3 py-2">
            <span className="text-[12px] font-medium text-ink">
              标注与笔记 ({annotations.length})
            </span>
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              aria-label="关闭标注列表"
              className="flex h-6 w-6 items-center justify-center rounded text-muted hover:bg-[#F4F4F1] hover:text-ink"
            >
              <X size={13} aria-hidden="true" />
            </button>
          </div>

          {canSaveActiveHighlight && activeHighlight ? (
            <div className="border-b border-line bg-[#FFFDF0] px-3 py-2">
              <button
                type="button"
                onClick={() => void handleSaveCurrentCitation()}
                disabled={savingHighlight}
                className="flex w-full items-center justify-center gap-1.5 rounded-md border border-[#E6CA63] bg-white px-2.5 py-1.5 text-[11.5px] font-medium text-[#854D0E] transition-colors hover:bg-[#FEFCE8] disabled:opacity-50"
              >
                {savingHighlight ? (
                  <Loader2 size={12} className="animate-spin" aria-hidden="true" />
                ) : (
                  <Plus size={12} aria-hidden="true" />
                )}
                将当前高亮引用保存为持久标注
              </button>
            </div>
          ) : null}

          {annotations.length > 3 ? (
            <div className="border-b border-line px-3 py-2">
              <input
                type="text"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
                placeholder="筛选摘录、备注或页码…"
                aria-label="筛选标注"
                className="h-7 w-full rounded-md border border-line bg-[#FAF9F6] px-2.5 text-[11.5px] text-ink placeholder:text-[#9A9A95] focus:border-accent/50 focus:bg-white focus:outline-none"
              />
            </div>
          ) : null}

          <div className="min-h-0 flex-1 overflow-y-auto p-2">
            {loading ? (
              <div className="flex items-center justify-center gap-2 py-8 text-[12px] text-muted">
                <Loader2 size={14} className="animate-spin" aria-hidden="true" />
                <span>读取标注…</span>
              </div>
            ) : filtered.length === 0 ? (
              <div className="px-3 py-7 text-center text-[12px] leading-5 text-muted">
                {annotations.length === 0
                  ? activeDoc.format === 'pdf'
                    ? '暂无标注。可按 H 在页面拖拽框选高亮，或收藏任意 AI 引用。'
                    : activeDoc.format === 'md'
                      ? '暂无标注。划选段落可保存高亮，或将 AI 伴读边注钉到对应小节。'
                      : '暂无标注。点击 AI 引用跳转后，可在此一键保存为持久标注。'
                  : '没有匹配的标注。'}
              </div>
            ) : (
              <ul className="space-y-2">
                {filtered.map((item) => {
                  const isEditing = editingId === item.storageId
                  const isBusy = savingId === item.storageId
                  const isSelected = selectedAnnotationId === item.storageId
                  return (
                    <li
                      key={item.storageId}
                      className={`rounded-lg border p-2.5 transition-colors ${
                        isSelected
                          ? 'border-[#CA8A04]/70 bg-[#FEFCE8]'
                          : 'border-line bg-[#FCFCFA]'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => {
                          onJumpAnnotation(item)
                          onOpenChange(false)
                        }}
                        className="block w-full text-left"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 font-mono text-[10px] text-[#854D0E]">
                            <span
                              className="h-2 w-2 rounded-full bg-[#EAB308]"
                              aria-hidden="true"
                            />
                            {item.page !== null
                              ? activeDoc.format === 'md'
                                ? `第 ${item.page} 节`
                                : `第 ${item.page} 页`
                              : 'EPUB 定位'}
                          </span>
                          <span className="text-[10px] text-muted">点击跳到原文</span>
                        </div>
                        <p className="mt-1.5 line-clamp-3 border-l-2 border-[#EAB308] pl-2 text-[12px] leading-5 text-[#33332E]">
                          {item.quote}
                        </p>
                      </button>

                      {isEditing ? (
                        <div className="mt-2 space-y-1.5">
                          <textarea
                            value={draftNote}
                            maxLength={4000}
                            onChange={(event) => setDraftNote(event.target.value)}
                            rows={3}
                            placeholder="写下你的理解、疑问或考点…"
                            aria-label="编辑标注备注"
                            className="w-full resize-none rounded-md border border-line bg-white px-2 py-1.5 text-[12px] leading-5 text-ink focus:border-accent/60 focus:outline-none"
                          />
                          <div className="flex justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => setEditingId(null)}
                              className="rounded px-2 py-1 text-[11px] text-muted hover:bg-[#F2F2EE]"
                            >
                              取消
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleSaveNote(item.storageId)}
                              className="inline-flex items-center gap-1 rounded bg-ink px-2.5 py-1 text-[11px] text-white hover:bg-[#2F2F2C] disabled:opacity-50"
                            >
                              {isBusy ? (
                                <Loader2 size={11} className="animate-spin" aria-hidden="true" />
                              ) : null}
                              保存
                            </button>
                          </div>
                        </div>
                      ) : item.note ? (
                        <p className="mt-1.5 whitespace-pre-wrap break-words rounded bg-white px-2 py-1.5 text-[11.5px] leading-5 text-[#4A4A45]">
                          {item.note}
                        </p>
                      ) : null}

                      {!isEditing ? (
                        <div className="mt-2 flex items-center justify-end gap-1 border-t border-line/70 pt-1.5">
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => {
                              setEditingId(item.storageId)
                              setDraftNote(item.note)
                              setPendingDelete(null)
                            }}
                            className="inline-flex items-center gap-1 rounded px-1.5 py-1 text-[10.5px] text-[#4A4A4A] hover:bg-[#EFEFEA] hover:text-ink"
                          >
                            <Pencil size={11} aria-hidden="true" />
                            {item.note ? '改备注' : '加备注'}
                          </button>

                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleAddCard(item)}
                            className="inline-flex items-center gap-1 rounded px-1.5 py-1 text-[10.5px] text-[#4A4A4A] hover:bg-[#EFEFEA] hover:text-ink"
                          >
                            {cardAddedId === item.storageId ? (
                              <>
                                <Check size={11} className="text-[#15803D]" aria-hidden="true" />
                                <span className="text-[#15803D]">已入待审</span>
                              </>
                            ) : (
                              <>
                                <GraduationCap size={11} aria-hidden="true" />
                                加入复习
                              </>
                            )}
                          </button>

                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleDelete(item.storageId)}
                            className={`inline-flex items-center gap-1 rounded px-1.5 py-1 text-[10.5px] transition-colors ${
                              pendingDelete === item.storageId
                                ? 'bg-[#FEE2E2] text-[#991B1B]'
                                : 'text-[#7A7A75] hover:bg-[#F7E8E8] hover:text-[#983434]'
                            }`}
                          >
                            <Trash2 size={11} aria-hidden="true" />
                            {pendingDelete === item.storageId ? '确认删除' : '删除'}
                          </button>
                        </div>
                      ) : null}
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}
