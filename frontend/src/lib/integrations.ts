import type { DocumentMeta } from '../types'

const ZOTERO_ITEM_KEY_RE = /^[A-Za-z0-9]{8}$/

export function isValidZoteroKey(key: string | null | undefined): boolean {
  return Boolean(key && ZOTERO_ITEM_KEY_RE.test(key.trim()))
}

/**
 * Build a native Zotero PDF deep link using the attachment's own itemKey
 * (never the parent item's key).
 */
export function zoteroOpenPdfUrl(
  attachmentKey: string | null | undefined,
  page?: number | null,
): string | null {
  const key = (attachmentKey ?? '').trim()
  if (!ZOTERO_ITEM_KEY_RE.test(key)) {
    return null
  }
  const base = `zotero://open-pdf/library/items/${key}`
  if (typeof page === 'number' && Number.isFinite(page) && page >= 1) {
    return `${base}?page=${Math.floor(page)}`
  }
  return base
}

export function zoteroUrlForDocument(
  document: DocumentMeta | null | undefined,
  page?: number | null,
): string | null {
  if (!document || document.format !== 'pdf') {
    return null
  }
  const ext = document.external_source
  if (!ext || ext.provider !== 'zotero') {
    return null
  }
  return zoteroOpenPdfUrl(ext.attachment_key, page)
}
