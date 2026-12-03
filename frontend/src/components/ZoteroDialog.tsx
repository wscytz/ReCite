import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  AlertCircle,
  BookMarked,
  Check,
  ExternalLink,
  FolderInput,
  Loader2,
  RotateCw,
  Search,
  X,
} from 'lucide-react'
import {
  ApiError,
  fetchIntegrationsStatus,
  importZoteroItem,
  listZoteroItems,
} from '../lib/api'
import { filterZoteroItems, zoteroOpenPdfUrl } from '../lib/integrations'
import { MATERIAL_KIND_OPTIONS, MATERIAL_META } from '../lib/material'
import type {
  DocumentMeta,
  MaterialKind,
  ZoteroAttachmentItem,
  ZoteroBridgeStatus,
} from '../types'

interface ZoteroDialogProps {
  open: boolean
  onClose: () => void
  onImported: (document: DocumentMeta, alreadyImported: boolean) => void
  onOpenDocument: (docId: string) => void
}

export function ZoteroDialog({
  open,
  onClose,
  onImported,
  onOpenDocument,
}: ZoteroDialogProps) {
  const [status, setStatus] = useState<ZoteroBridgeStatus | null>(null)
  const [items, setItems] = useState<ZoteroAttachmentItem[]>([])
  const [query, setQuery] = useState('')
  const [appliedQuery, setAppliedQuery] = useState('')
  const [kind, setKind] = useState<MaterialKind>('reference')
  const [loading, setLoading] = useState(false)
  const [importingKey, setImportingKey] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async (search = '') => {
    setLoading(true)
    setError(null)
    try {
      const integrations = await fetchIntegrationsStatus()
      setStatus(integrations.zotero)
      if (!integrations.zotero.available) {
        setItems([])
        setAppliedQuery(search.trim())
        return
      }
      const fetched = await listZoteroItems(search, 50)
      setItems(fetched)
      setAppliedQuery(search.trim())
    } catch (caught) {
      setError(
        caught instanceof ApiError || caught instanceof Error
          ? caught.message
          : '无法读取 Zotero 附件列表。',
      )
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!open) {
      return
    }
    setQuery('')
    setAppliedQuery('')
    void refresh('')
  }, [open, refresh])

  useEffect(() => {
    if (!open) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [onClose, open])

  const visibleItems = useMemo(
    () => filterZoteroItems(items, query, appliedQuery),
    [items, query, appliedQuery],
  )

  const handleImport = async (item: ZoteroAttachmentItem) => {
    if (importingKey) {
      return
    }
    setImportingKey(item.attachment_key)
    setError(null)
    try {
      const result = await importZoteroItem(item.attachment_key, kind)
      setItems((current) =>
        current.map((entry) =>
          entry.attachment_key === item.attachment_key
            ? { ...entry, already_imported_doc_id: result.document.id }
            : entry,
        ),
      )
      onImported(result.document, result.already_imported)
    } catch (caught) {
      setError(
        caught instanceof ApiError || caught instanceof Error
          ? caught.message
          : '导入 Zotero 附件失败。',
      )
    } finally {
      setImportingKey(null)
    }
  }

  if (!open) {
    return null
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/25 px-4 py-6 backdrop-blur-[1px]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="从本机 Zotero 导入"
        className="menu-enter flex max-h-[82vh] w-full max-w-[680px] flex-col overflow-hidden rounded-xl border border-[#DDDDD8] bg-white shadow-[0_24px_64px_rgba(20,20,20,0.18)]"
      >
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <div className="flex items-center gap-2">
            <BookMarked size={15} className="text-[#4A4A4A]" aria-hidden="true" />
            <h2 className="text-[13.5px] font-semibold text-ink">
              从本机 Zotero 导入
            </h2>
            {status ? (
              <span
                className={`rounded-full px-2 py-0.5 font-mono text-[10px] ${
                  status.available
                    ? 'bg-[#DCFCE7] text-[#166534]'
                    : 'bg-[#F3F3EF] text-[#6F6F6A]'
                }`}
              >
                {status.available ? '已连接 23119' : '未连接'}
              </span>
            ) : null}
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => void refresh(query)}
              disabled={loading}
              aria-label="重新扫描 Zotero"
              title="重新扫描"
              className="flex h-7 w-7 items-center justify-center rounded-md text-muted hover:bg-[#F4F4F1] hover:text-ink disabled:opacity-40"
            >
              <RotateCw size={13} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭 Zotero 导入"
              className="flex h-7 w-7 items-center justify-center rounded-md text-muted hover:bg-[#F4F4F1] hover:text-ink"
            >
              <X size={14} aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-[#FAF9F6] px-4 py-2.5">
          <form
            onSubmit={(event) => {
              event.preventDefault()
              void refresh(query)
            }}
            className="flex min-w-[200px] flex-1 items-center gap-2 rounded-md border border-line bg-white px-2.5"
          >
            <Search size={13} className="shrink-0 text-muted" aria-hidden="true" />
            <input
              type="text"
              value={query}
              onChange={(event) => {
                const next = event.target.value
                setQuery(next)
                if (!next.trim() && appliedQuery) {
                  void refresh('')
                }
              }}
              placeholder="筛选标题、文件名或回车查询 Zotero…"
              aria-label="搜索 Zotero 附件"
              className="h-7 min-w-0 flex-1 bg-transparent text-[12px] text-ink placeholder:text-[#9A9A95] focus:outline-none"
            />
          </form>

          <div className="flex items-center gap-1.5 text-[11px]">
            <span className="text-muted">导入为</span>
            <div className="inline-flex rounded-md border border-line bg-white p-0.5">
              {MATERIAL_KIND_OPTIONS.map((option) => {
                const meta = MATERIAL_META[option]
                const active = kind === option
                return (
                  <button
                    key={option}
                    type="button"
                    onClick={() => setKind(option)}
                    className={`rounded px-2 py-0.5 text-[11px] transition-colors ${
                      active ? 'font-medium' : 'text-[#5B5B56] hover:bg-[#F5F5F2]'
                    }`}
                    style={
                      active
                        ? {
                            backgroundColor: `rgba(${meta.rgb}, 0.1)`,
                            color: meta.color,
                          }
                        : undefined
                    }
                  >
                    {meta.shortLabel === '资料' ? '现实资料' : '课本'}
                  </button>
                )
              })}
            </div>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-3">
          {error ? (
            <div
              role="alert"
              className="mb-3 flex items-start gap-2 rounded-md border border-[#F0C9C9] bg-[#FFF8F8] px-3 py-2 text-[12px] leading-5 text-[#983434]"
            >
              <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
              <span className="min-w-0 break-words">{error}</span>
            </div>
          ) : null}

          {loading && items.length === 0 ? (
            <div className="flex items-center justify-center gap-2 py-12 text-[12.5px] text-muted">
              <Loader2 size={16} className="animate-spin" aria-hidden="true" />
              <span>正在连接本机 Zotero…</span>
            </div>
          ) : status && !status.available ? (
            <div className="rounded-lg border border-line bg-[#FAF9F6] p-5 text-[12.5px] leading-6 text-[#4A4A45]">
              <p className="font-medium text-ink">{status.reason}</p>
              <p className="mt-2 text-[12px] text-muted">
                只访问本机 <code className="font-mono">{status.api_base}</code>，不引入远程 API Key，也不会移动或改写 Zotero 文件。
                如使用 ZotMoov 等链接附件，请在 <code className="font-mono">backend/.env</code> 设置{' '}
                <code className="font-mono">ZOTERO_LINKED_ATTACHMENT_BASE_DIR</code>。
              </p>
            </div>
          ) : visibleItems.length === 0 ? (
            <div className="py-12 text-center text-[12.5px] text-muted">
              未找到可导入的本地 PDF / EPUB 附件。
            </div>
          ) : (
            <ul className="space-y-2">
              {visibleItems.map((item) => {
                const isImporting = importingKey === item.attachment_key
                const zoteroHref =
                  item.format === 'pdf' ? zoteroOpenPdfUrl(item.attachment_key) : null
                return (
                  <li
                    key={item.attachment_key}
                    className="rounded-lg border border-line bg-[#FCFCFA] px-3 py-2.5"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate text-[12.5px] font-medium text-ink">
                            {item.title}
                          </span>
                          <span className="rounded border border-line bg-white px-1 font-mono text-[9px] uppercase text-[#6F6F6A]">
                            {item.format}
                          </span>
                          <span className="rounded bg-[#F0F0EC] px-1.5 py-0.5 font-mono text-[9px] text-[#5B5B56]">
                            {item.link_mode === 'linked_file'
                              ? 'linked_file'
                              : item.link_mode === 'imported_url'
                                ? '已存储副本'
                                : 'imported_file'}
                          </span>
                        </div>
                        <p className="mt-0.5 truncate font-mono text-[10.5px] text-muted">
                          {item.filename || item.attachment_key} · key={item.attachment_key}
                        </p>
                        {!item.resolvable && item.error ? (
                          <p className="mt-1 text-[11px] leading-4 text-[#983434]">
                            {item.error}
                          </p>
                        ) : null}
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        {zoteroHref ? (
                          <a
                            href={zoteroHref}
                            title="在 Zotero 中打开"
                            className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-white px-2 text-[10.5px] text-[#4A4A4A] hover:bg-[#F5F5F2]"
                          >
                            <ExternalLink size={11} aria-hidden="true" />
                            Zotero
                          </a>
                        ) : null}

                        {item.already_imported_doc_id ? (
                          <button
                            type="button"
                            onClick={() => {
                              onOpenDocument(item.already_imported_doc_id!)
                              onClose()
                            }}
                            className="inline-flex h-7 items-center gap-1 rounded-md border border-[#C9E2CF] bg-[#F6FBF7] px-2.5 text-[11px] text-[#2F6B43] hover:bg-[#EAF5EE]"
                          >
                            <Check size={11} aria-hidden="true" />
                            已导入 · 打开
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={!item.resolvable || Boolean(importingKey)}
                            onClick={() => void handleImport(item)}
                            className="inline-flex h-7 items-center gap-1 rounded-md bg-ink px-2.5 text-[11px] text-white transition-colors hover:bg-[#2F2F2C] disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            {isImporting ? (
                              <Loader2 size={11} className="animate-spin" aria-hidden="true" />
                            ) : (
                              <FolderInput size={11} aria-hidden="true" />
                            )}
                            导入
                          </button>
                        )}
                      </div>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </div>

        <div className="border-t border-line bg-[#FAF9F6] px-4 py-2 text-[10.5px] text-muted">
          只读导入到本地阅读器队列；Zotero 原始文件保持原位不动。导入后的 PDF 支持按 attachmentKey 一键跳回 Zotero。
        </div>
      </div>
    </div>
  )
}
