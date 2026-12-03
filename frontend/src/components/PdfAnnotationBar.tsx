import { useEffect, useRef, useState } from 'react'
import { Check, GraduationCap, Highlighter, Loader2, Pencil, Trash2, X } from 'lucide-react'
import type { ParsedAnnotation } from '../lib/annotations'
import type { BBox } from '../types'

export interface AnnotationDraft {
  page: number
  bboxes: BBox[]
  quote: string
  prefix: string
  suffix: string
}

interface PdfAnnotationComposerProps {
  draft: AnnotationDraft
  saving: boolean
  onSave: (quote: string, note: string) => Promise<void>
  onCancel: () => void
}

export function PdfAnnotationComposer({
  draft,
  saving,
  onSave,
  onCancel,
}: PdfAnnotationComposerProps) {
  const [quote, setQuote] = useState(draft.quote)
  const [note, setNote] = useState('')
  const quoteInputRef = useRef<HTMLInputElement>(null)
  const noteInputRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    setQuote(draft.quote)
    setNote('')
    window.setTimeout(() => {
      if (draft.quote.trim()) {
        noteInputRef.current?.focus()
      } else {
        quoteInputRef.current?.focus()
      }
    }, 10)
  }, [draft])

  const canSave = quote.trim().length > 0 && !saving

  return (
    <div
      className="mx-auto w-[min(92%,520px)] rounded-lg border border-[#E6CA63] bg-white/98 p-3 shadow-[0_14px_38px_rgba(20,20,20,0.14)] backdrop-blur-[2px]"
      role="dialog"
      aria-label="保存标注"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-[11.5px] font-medium text-[#854D0E]">
          <Highlighter size={12} aria-hidden="true" />
          新建标注 · 第 {draft.page} 页
        </span>
        <button
          type="button"
          onClick={onCancel}
          aria-label="取消标注"
          className="flex h-6 w-6 items-center justify-center rounded text-muted hover:bg-[#F4F4F1] hover:text-ink"
        >
          <X size={13} aria-hidden="true" />
        </button>
      </div>

      <div className="mt-2 space-y-2">
        <div>
          <label className="mb-1 block text-[10.5px] text-muted" htmlFor="pdf-ann-quote">
            原文摘录（用于版面变化后重定位）
          </label>
          <input
            id="pdf-ann-quote"
            ref={quoteInputRef}
            type="text"
            value={quote}
            onChange={(event) => setQuote(event.target.value)}
            placeholder="未识别到文字层，请填写简短摘录或公式名称…"
            className="h-8 w-full rounded-md border border-line bg-[#FAF9F6] px-2.5 text-[12px] text-ink placeholder:text-[#9A9A95] focus:border-accent/55 focus:bg-white focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-[10.5px] text-muted" htmlFor="pdf-ann-note">
            笔记（可选）
          </label>
          <textarea
            id="pdf-ann-note"
            ref={noteInputRef}
            value={note}
            maxLength={4000}
            onChange={(event) => setNote(event.target.value)}
            onKeyDown={(event) => {
              if (!event.nativeEvent.isComposing && (event.metaKey || event.ctrlKey) && event.key === 'Enter' && canSave) {
                event.preventDefault()
                void onSave(quote, note)
              }
            }}
            rows={2}
            placeholder="记下你的理解、推导思路或疑问…（⌘/Ctrl + Enter 保存）"
            className="w-full resize-none rounded-md border border-line bg-white px-2.5 py-1.5 text-[12px] leading-5 text-ink placeholder:text-[#9A9A95] focus:border-accent/55 focus:outline-none"
          />
        </div>

        <div className="flex items-center justify-end gap-1.5">
          <button
            type="button"
            onClick={onCancel}
            className="h-7 rounded-md px-2.5 text-[11.5px] text-muted hover:bg-[#F4F4F1] hover:text-ink"
          >
            取消
          </button>
          <button
            type="button"
            disabled={!canSave}
            onClick={() => void onSave(quote, note)}
            className="inline-flex h-7 items-center gap-1.5 rounded-md bg-ink px-3 text-[11.5px] font-medium text-white transition-colors hover:bg-[#2F2F2C] disabled:cursor-not-allowed disabled:opacity-40"
          >
            {saving ? <Loader2 size={12} className="animate-spin" aria-hidden="true" /> : null}
            保存标注
          </button>
        </div>
      </div>
    </div>
  )
}

interface PdfAnnotationInspectorProps {
  annotation: ParsedAnnotation
  onClose: () => void
  onUpdateNote: (storageId: string, note: string) => Promise<void>
  onDelete: (storageId: string) => Promise<void>
  onAddCard: (annotation: ParsedAnnotation) => Promise<void>
}

export function PdfAnnotationInspector({
  annotation,
  onClose,
  onUpdateNote,
  onDelete,
  onAddCard,
}: PdfAnnotationInspectorProps) {
  const [editing, setEditing] = useState(false)
  const [draftNote, setDraftNote] = useState(annotation.note)
  const [busy, setBusy] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [cardAdded, setCardAdded] = useState(false)

  useEffect(() => {
    setEditing(false)
    setDraftNote(annotation.note)
    setConfirmDelete(false)
    setCardAdded(false)
  }, [annotation.storageId, annotation.note])

  useEffect(() => {
    if (!confirmDelete) {
      return
    }
    const timer = window.setTimeout(() => setConfirmDelete(false), 3000)
    return () => window.clearTimeout(timer)
  }, [confirmDelete])

  const handleSave = async () => {
    setBusy(true)
    try {
      await onUpdateNote(annotation.storageId, draftNote)
      setEditing(false)
    } finally {
      setBusy(false)
    }
  }

  const handleDelete = async () => {
    if (!confirmDelete) {
      setConfirmDelete(true)
      return
    }
    setBusy(true)
    try {
      await onDelete(annotation.storageId)
      onClose()
    } finally {
      setBusy(false)
    }
  }

  const handleAddCard = async () => {
    setBusy(true)
    try {
      await onAddCard(annotation)
      setCardAdded(true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      className="mx-auto w-[min(92%,520px)] rounded-lg border border-[#E6CA63] bg-white/98 p-3 shadow-[0_14px_38px_rgba(20,20,20,0.14)] backdrop-blur-[2px]"
      role="dialog"
      aria-label="查看标注"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#854D0E]">
          <span className="h-2 w-2 rounded-full bg-[#EAB308]" aria-hidden="true" />
          已保存标注 · 第 {annotation.page ?? '?'} 页
        </span>
        <button
          type="button"
          onClick={onClose}
          aria-label="关闭标注详情"
          className="flex h-6 w-6 items-center justify-center rounded text-muted hover:bg-[#F4F4F1] hover:text-ink"
        >
          <X size={13} aria-hidden="true" />
        </button>
      </div>

      <p className="mt-2 line-clamp-3 border-l-2 border-[#EAB308] pl-2.5 text-[12px] leading-5 text-[#33332E]">
        {annotation.quote}
      </p>

      {editing ? (
        <div className="mt-2 space-y-1.5">
          <textarea
            value={draftNote}
            maxLength={4000}
            onChange={(event) => setDraftNote(event.target.value)}
            rows={2}
            aria-label="编辑备注"
            className="w-full resize-none rounded-md border border-line bg-white px-2.5 py-1.5 text-[12px] leading-5 text-ink focus:border-accent/60 focus:outline-none"
          />
          <div className="flex justify-end gap-1.5">
            <button
              type="button"
              onClick={() => {
                setEditing(false)
                setDraftNote(annotation.note)
              }}
              className="rounded px-2 py-1 text-[11px] text-muted hover:bg-[#F2F2EE]"
            >
              取消
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleSave()}
              className="inline-flex items-center gap-1 rounded bg-ink px-2.5 py-1 text-[11px] text-white hover:bg-[#2F2F2C] disabled:opacity-50"
            >
              {busy ? <Loader2 size={11} className="animate-spin" aria-hidden="true" /> : null}
              保存
            </button>
          </div>
        </div>
      ) : annotation.note ? (
        <p className="mt-2 whitespace-pre-wrap break-words rounded bg-[#FAF9F6] px-2.5 py-1.5 text-[12px] leading-5 text-[#454540]">
          {annotation.note}
        </p>
      ) : null}

      {!editing ? (
        <div className="mt-2.5 flex items-center justify-end gap-1.5 border-t border-line/70 pt-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => setEditing(true)}
            className="inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] text-[#4A4A4A] hover:bg-[#F4F4F1] hover:text-ink"
          >
            <Pencil size={11} aria-hidden="true" />
            {annotation.note ? '改备注' : '加备注'}
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() => void handleAddCard()}
            className="inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] text-[#4A4A4A] hover:bg-[#F4F4F1] hover:text-ink"
          >
            {cardAdded ? (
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
            disabled={busy}
            onClick={() => void handleDelete()}
            className={`inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] transition-colors ${
              confirmDelete
                ? 'bg-[#FEE2E2] text-[#991B1B]'
                : 'text-[#7A7A75] hover:bg-[#F7E8E8] hover:text-[#983434]'
            }`}
          >
            <Trash2 size={11} aria-hidden="true" />
            {confirmDelete ? '确认删除' : '删除'}
          </button>
        </div>
      ) : null}
    </div>
  )
}
