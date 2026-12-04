/**
 * Deep links into the reader: `?doc=<id>&chunk=<chunk_id>&page=<n>`.
 *
 * The same shape is produced by the local MCP server (every search result
 * carries a `reader_url`) and by the reader's own "copy link" action, so a
 * link pasted into notes, chat, or an agent's answer lands on the same page.
 */

const DOC_ID_PATTERN = /^[0-9a-f]{12}$/
const PAGE_PATTERN = /^[1-9]\d{0,4}$/
// Chunk ids are `{doc_id}_p{page}_{n}` (n starts at 0 on every page).
const CHUNK_ID_PATTERN = /^([0-9a-f]{12})_p([1-9]\d{0,4})_(\d{1,6})$/

export interface ReaderLink {
  docId: string
  chunkId?: string
  page?: number
}

/**
 * Parse a query string. Returns null unless it names a valid document; a
 * chunk that belongs to another document is ignored rather than trusted.
 */
export function parseReaderLink(search: string): ReaderLink | null {
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search)
  const docId = (params.get('doc') ?? '').trim().toLowerCase()
  if (!DOC_ID_PATTERN.test(docId)) {
    return null
  }

  const link: ReaderLink = { docId }
  const chunkId = (params.get('chunk') ?? '').trim().toLowerCase()
  const chunk = CHUNK_ID_PATTERN.exec(chunkId)
  if (chunk && chunk[1] === docId) {
    link.chunkId = chunkId
  }

  const page = (params.get('page') ?? '').trim()
  if (PAGE_PATTERN.test(page)) {
    link.page = Number(page)
  }
  return link
}

/** Build the link for a document, optionally a chunk and/or a page. */
export function buildReaderLink(
  target: { docId: string; chunkId?: string | null; page?: number | null },
  origin: string,
): string {
  const params = new URLSearchParams({ doc: target.docId })
  if (target.chunkId) {
    params.set('chunk', target.chunkId)
  }
  if (target.page && target.page >= 1) {
    params.set('page', String(Math.trunc(target.page)))
  }
  return `${origin.replace(/\/+$/, '')}/?${params.toString()}`
}

/**
 * The chunk a page-only link should highlight: the first one stored on that
 * page. It is resolved through `GET /api/chunks/{id}`, so a page without text
 * simply opens without a highlight.
 */
export function firstChunkIdOnPage(docId: string, page: number): string {
  return `${docId}_p${Math.trunc(page)}_0`
}
