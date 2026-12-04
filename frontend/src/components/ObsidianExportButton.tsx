import { useEffect, useState } from 'react'
import { Loader2, NotebookPen } from 'lucide-react'
import { ApiError, exportDocumentToObsidian, fetchObsidianStatus } from '../lib/api'

interface ObsidianExportButtonProps {
  docId: string
  onNotice: (message: string) => void
}

/**
 * One-click export of the current document's annotations and cards into the
 * single folder configured by OBSIDIAN_EXPORT_DIR. Hidden while that optional
 * folder is not configured.
 */
export function ObsidianExportButton({ docId, onNotice }: ObsidianExportButtonProps) {
  const [available, setAvailable] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    fetchObsidianStatus()
      .then((status) => {
        if (!cancelled) {
          setAvailable(status.available)
        }
      })
      .catch(() => {
        // The optional export stays hidden when it cannot be checked.
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (!available) {
    return null
  }

  const handleClick = async () => {
    if (busy) {
      return
    }
    setBusy(true)
    try {
      const result = await exportDocumentToObsidian(docId)
      onNotice(
        `已导出到 Obsidian：${result.filename}（标注 ${result.annotations} · 卡片 ${result.cards}）`,
      )
    } catch (error) {
      onNotice(
        error instanceof ApiError || error instanceof Error
          ? error.message
          : '导出到 Obsidian 失败。',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <button
      type="button"
      onClick={() => void handleClick()}
      disabled={busy}
      aria-label="导出标注与卡片到 Obsidian"
      title="导出这份资料的标注与卡片到已配置的 Obsidian 目录（只写该目录）"
      className="flex h-7 items-center gap-1 rounded-md border border-line bg-white px-2 text-[10px] text-[#4A4A4A] transition-colors hover:border-[#CFCFCB] hover:bg-[#F9F9F7] hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
    >
      {busy ? (
        <Loader2 size={12} className="animate-spin" aria-hidden="true" />
      ) : (
        <NotebookPen size={12} strokeWidth={1.9} aria-hidden="true" />
      )}
      <span>Obsidian</span>
    </button>
  )
}
