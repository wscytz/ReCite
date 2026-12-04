import type {
  AnkiPushResult,
  Annotation,
  ApiSettings,
  BoardDetail,
  BoardGraph,
  BoardSummary,
  CardSource,
  CardStatus,
  ChatMode,
  Chunk,
  CitationMap,
  ContextualStats,
  Deck,
  DocumentDetail,
  DocumentMeta,
  ExplainMode,
  ExplainResponse,
  IntegrationsStatus,
  MarkdownDocumentPayload,
  MaterialKind,
  PodcastDetail,
  PodcastSummary,
  ReviewCard,
  ReviewStats,
  ReviewSummary,
  ServerStatus,
  SnipAttachment,
  TocEntry,
  TutorState,
  ZoteroAttachmentItem,
  ZoteroAutoImportStatus,
  ObsidianExportStatus,
} from '../types'

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') ?? ''

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

interface DocumentResponse {
  document: DocumentMeta
}

interface DocumentsResponse {
  documents: DocumentMeta[]
}

type StreamEvent =
  | { type: 'citations'; data: CitationMap }
  | { type: 'tutor'; data: TutorState }
  | { type: 'delta'; content: string }
  | { type: 'error'; message: string }
  | { type: 'done' }

export interface ChatStreamHandlers {
  onCitations: (citations: CitationMap) => void
  onTutor?: (state: TutorState) => void
  onDelta: (content: string) => void
  onError: (message: string) => void
  onDone: () => void
}

export async function listDocuments(): Promise<DocumentMeta[]> {
  const response = await fetch(`${API_BASE}/api/documents`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as DocumentsResponse
  return body.documents
}

export async function getDocument(docId: string): Promise<DocumentDetail> {
  const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(docId)}`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as DocumentDetail
}

export async function fetchChunk(chunkId: string): Promise<Chunk> {
  const response = await fetch(`${API_BASE}/api/chunks/${encodeURIComponent(chunkId)}`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { chunk: Chunk }
  return body.chunk
}

export async function uploadDocument(
  file: File,
  kind: MaterialKind,
): Promise<DocumentMeta> {
  const form = new FormData()
  form.append('file', file)
  form.append('kind', kind)
  const response = await fetch(`${API_BASE}/api/documents`, {
    method: 'POST',
    body: form,
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as DocumentResponse
  return body.document
}

export async function deleteDocument(docId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(docId)}`, {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
}

export async function reparseDocument(docId: string): Promise<DocumentMeta> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/reparse`,
    { method: 'POST' },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as DocumentResponse
  return body.document
}

export async function fetchDocumentBytes(docId: string, signal?: AbortSignal): Promise<ArrayBuffer> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/file`,
    { signal },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return response.arrayBuffer()
}

export async function fetchMarkdownDocument(
  docId: string,
  signal?: AbortSignal,
): Promise<MarkdownDocumentPayload> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/markdown`,
    { signal },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as MarkdownDocumentPayload
}

export async function createMarkdownDocument(payload: {
  title: string
  content: string
  kind?: MaterialKind
  source_doc_ids?: string[]
  origin?: 'ai_note' | 'manual'
}): Promise<DocumentMeta> {
  const response = await fetch(`${API_BASE}/api/documents/markdown`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as DocumentResponse
  return body.document
}

export async function explainPassage(
  payload: {
    doc_id: string
    section: number
    quote: string
    section_text?: string
    heading?: string
    mode: ExplainMode
    user_note?: string
    compare_doc_ids?: string[]
  },
  settings: ApiSettings,
  signal?: AbortSignal,
): Promise<ExplainResponse> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (settings.apiKey.trim()) {
    headers['X-API-Key'] = settings.apiKey.trim()
  }
  if (settings.baseUrl.trim()) {
    headers['X-Base-URL'] = settings.baseUrl.trim()
  }
  if (settings.model.trim()) {
    headers['X-Model'] = settings.model.trim()
  }
  const response = await fetch(`${API_BASE}/api/explain`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
    signal,
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ExplainResponse
}

export async function fetchStatus(): Promise<ServerStatus> {
  const response = await fetch(`${API_BASE}/api/status`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ServerStatus
}

export async function fetchIntegrationsStatus(): Promise<IntegrationsStatus> {
  const response = await fetch(`${API_BASE}/api/integrations/status`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as IntegrationsStatus
}

export async function fetchObsidianStatus(): Promise<ObsidianExportStatus> {
  const response = await fetch(`${API_BASE}/api/integrations/obsidian`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ObsidianExportStatus
}

export async function exportDocumentToObsidian(docId: string): Promise<{
  filename: string
  directory: string
  annotations: number
  cards: number
  reader_url: string | null
}> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/export/obsidian`,
    { method: 'POST' },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as {
    filename: string
    directory: string
    annotations: number
    cards: number
    reader_url: string | null
  }
}

export async function listZoteroItems(
  query = '',
  limit = 40,
): Promise<ZoteroAttachmentItem[]> {
  const params = new URLSearchParams({ limit: String(limit) })
  if (query.trim()) {
    params.set('q', query.trim())
  }
  const response = await fetch(`${API_BASE}/api/integrations/zotero/items?${params.toString()}`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { items: ZoteroAttachmentItem[] }
  return body.items
}

export async function importZoteroItem(
  attachmentKey: string,
  kind: MaterialKind = 'reference',
): Promise<{ document: DocumentMeta; already_imported: boolean }> {
  const response = await fetch(`${API_BASE}/api/integrations/zotero/import`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ attachment_key: attachmentKey, kind }),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as { document: DocumentMeta; already_imported: boolean }
}

export async function fetchZoteroAutoImport(): Promise<ZoteroAutoImportStatus> {
  const response = await fetch(`${API_BASE}/api/integrations/zotero/auto-import`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ZoteroAutoImportStatus
}

/** Switch auto-import of newly saved Zotero attachments on or off. */
export async function setZoteroAutoImport(enabled: boolean): Promise<ZoteroAutoImportStatus> {
  const response = await fetch(`${API_BASE}/api/integrations/zotero/auto-import`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ZoteroAutoImportStatus
}

/** Look for new Zotero attachments now instead of waiting for the next interval. */
export async function checkZoteroAutoImport(): Promise<{
  imported: DocumentMeta[]
  status: ZoteroAutoImportStatus
}> {
  const response = await fetch(`${API_BASE}/api/integrations/zotero/auto-import/check`, {
    method: 'POST',
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as { imported: DocumentMeta[]; status: ZoteroAutoImportStatus }
}

export async function pushCardsToAnki(payload: {
  deck_name?: string
  status?: 'active' | 'pending' | 'suspended' | 'all'
  deck_id?: string
  card_ids?: string[]
}): Promise<AnkiPushResult> {
  const response = await fetch(`${API_BASE}/api/integrations/anki/push`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as AnkiPushResult
}

export async function fetchContextualStats(): Promise<ContextualStats> {
  const response = await fetch(`${API_BASE}/api/contextual/stats`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ContextualStats
}

export async function runContextual(): Promise<{ queued: number; document_ids: string[] }> {
  const response = await fetch(`${API_BASE}/api/contextual/run`, { method: 'POST' })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as { queued: number; document_ids: string[] }
}

export function podcastAudioUrl(podcastId: string): string {
  return `${API_BASE}/api/podcasts/${encodeURIComponent(podcastId)}/audio`
}

export async function listPodcasts(): Promise<PodcastSummary[]> {
  const response = await fetch(`${API_BASE}/api/podcasts`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { podcasts: PodcastSummary[] }
  return body.podcasts
}

export async function createPodcast(input: {
  doc_ids: string[]
  title?: string
  focus?: string
}): Promise<PodcastDetail> {
  const response = await fetch(`${API_BASE}/api/podcasts`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { podcast: PodcastDetail }
  return body.podcast
}

export async function loadPodcast(podcastId: string): Promise<PodcastDetail> {
  const response = await fetch(`${API_BASE}/api/podcasts/${encodeURIComponent(podcastId)}`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { podcast: PodcastDetail }
  return body.podcast
}

export async function retryPodcast(podcastId: string): Promise<PodcastDetail> {
  const response = await fetch(`${API_BASE}/api/podcasts/${encodeURIComponent(podcastId)}/retry`, {
    method: 'POST',
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { podcast: PodcastDetail }
  return body.podcast
}

export async function deletePodcast(podcastId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/podcasts/${encodeURIComponent(podcastId)}`, {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
}

export async function listBoards(): Promise<BoardSummary[]> {  const response = await fetch(`${API_BASE}/api/boards`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { boards: BoardSummary[] }
  return body.boards
}

export async function createBoard(title?: string): Promise<BoardDetail> {
  const response = await fetch(`${API_BASE}/api/boards`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title: title?.trim() || undefined }),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { board: BoardDetail }
  return body.board
}

export async function loadBoard(boardId: string): Promise<BoardDetail> {
  const response = await fetch(`${API_BASE}/api/boards/${encodeURIComponent(boardId)}`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { board: BoardDetail }
  return body.board
}

export async function saveBoard(
  boardId: string,
  graph: BoardGraph,
  title: string,
): Promise<BoardDetail> {
  const response = await fetch(`${API_BASE}/api/boards/${encodeURIComponent(boardId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title, graph }),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { board: BoardDetail }
  return body.board
}

export async function deleteBoard(boardId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/boards/${encodeURIComponent(boardId)}`, {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
}

export async function listAnnotations(docId: string): Promise<Annotation[]> {
  const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(docId)}/annotations`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { annotations: Annotation[] }
  return body.annotations
}

export async function createAnnotation(
  docId: string,
  payload: unknown,
): Promise<Annotation> {
  const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(docId)}/annotations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { annotation: Annotation }
  return body.annotation
}

export async function updateAnnotation(
  docId: string,
  annotationId: string,
  payload: { body?: string; motivation?: string },
): Promise<Annotation> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/annotations/${encodeURIComponent(annotationId)}`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { annotation: Annotation }
  return body.annotation
}

export async function deleteAnnotation(docId: string, annotationId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/annotations/${encodeURIComponent(annotationId)}`,
    { method: 'DELETE' },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
}

export async function searchLibrary(
  query: string,
  options: { docIds?: string[]; limit?: number; signal?: AbortSignal } = {},
): Promise<{ query: string; results: Chunk[] }> {
  const params = new URLSearchParams({ q: query })
  if (options.limit) {
    params.set('limit', String(options.limit))
  }
  for (const docId of options.docIds ?? []) {
    params.append('doc_ids', docId)
  }
  const response = await fetch(`${API_BASE}/api/search?${params.toString()}`, {
    signal: options.signal,
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as { query: string; results: Chunk[] }
}

export interface ChatStreamParams {
  docIds: string[]
  question: string
  settings: ApiSettings
  snip: SnipAttachment | null
  signal: AbortSignal
  handlers: ChatStreamHandlers
  mode?: ChatMode
  tutorSessionId?: string | null
  forceReveal?: boolean
  history?: Array<{ role: 'user' | 'assistant'; content: string }>
}

export async function streamChat({
  docIds,
  question,
  settings,
  snip,
  signal,
  handlers,
  mode = 'quick',
  tutorSessionId = null,
  forceReveal = false,
  history = [],
}: ChatStreamParams): Promise<void> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  }
  if (settings.apiKey.trim()) {
    headers['X-API-Key'] = settings.apiKey.trim()
  }
  if (settings.baseUrl.trim()) {
    headers['X-Base-URL'] = settings.baseUrl.trim()
  }
  if (settings.model.trim()) {
    headers['X-Model'] = settings.model.trim()
  }
  if (settings.lightModel.trim()) {
    headers['X-Light-Model'] = settings.lightModel.trim()
  }

  const body: Record<string, unknown> = {
    doc_ids: docIds,
    question,
    mode,
  }
  if (mode === 'socratic') {
    body.force_reveal = forceReveal
    if (tutorSessionId) {
      body.tutor_session_id = tutorSessionId
    }
    if (history.length > 0) {
      body.history = history
    }
  }
  if (snip) {
    body.image_base64 = snip.imageBase64
    body.page = snip.page
    body.page_text = snip.pageText
    body.snip_doc_id = snip.docId
  }

  const response = await fetch(`${API_BASE}/api/chat`, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal,
  })

  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  if (!response.body) {
    throw new ApiError('浏览器无法读取流式响应。', 0)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let isDone = false

  const handleBlock = (block: string): void => {
    const data = block
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n')

    if (!data) {
      return
    }

    let event: StreamEvent
    try {
      event = JSON.parse(data) as StreamEvent
    } catch {
      return
    }

    if (event.type === 'citations') {
      handlers.onCitations(event.data)
    } else if (event.type === 'tutor') {
      handlers.onTutor?.(event.data)
    } else if (event.type === 'delta') {
      handlers.onDelta(event.content)
    } else if (event.type === 'error') {
      handlers.onError(event.message)
    } else if (event.type === 'done') {
      isDone = true
      handlers.onDone()
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) {
        break
      }
      buffer += decoder.decode(value, { stream: true })

      let separator = /\r?\n\r?\n/.exec(buffer)
      while (separator) {
        const block = buffer.slice(0, separator.index)
        buffer = buffer.slice(separator.index + separator[0].length)
        handleBlock(block)
        separator = /\r?\n\r?\n/.exec(buffer)
      }
    }

    buffer += decoder.decode()
    if (buffer.trim()) {
      handleBlock(buffer)
    }
  } finally {
    reader.releaseLock()
  }

  if (!isDone) {
    handlers.onDone()
  }
}

export interface DiagramRepairResult {
  repaired: string | null
  error: string | null
}

export async function repairDiagram(
  kind: 'mermaid' | 'markmap',
  source: string,
  error: string,
  settings: ApiSettings,
): Promise<DiagramRepairResult> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (settings.apiKey.trim()) {
    headers['X-API-Key'] = settings.apiKey.trim()
  }
  if (settings.baseUrl.trim()) {
    headers['X-Base-URL'] = settings.baseUrl.trim()
  }
  if (settings.model.trim()) {
    headers['X-Model'] = settings.model.trim()
  }
  if (settings.lightModel.trim()) {
    headers['X-Light-Model'] = settings.lightModel.trim()
  }
  let response: Response
  try {
    response = await fetch(`${API_BASE}/api/diagrams/repair`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ kind, source, error }),
    })
  } catch {
    return { repaired: null, error: '无法连接后端服务。' }
  }
  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const body = (await response.json()) as { detail?: unknown }
      if (typeof body.detail === 'string' && body.detail.trim()) {
        detail = body.detail.trim()
      }
    } catch {
      // A non-JSON error still has a useful status code.
    }
    return { repaired: null, error: detail }
  }
  const body = (await response.json()) as { repaired: string | null }
  return { repaired: body.repaired, error: null }
}

export async function createCard(payload: {
  front: string
  back: string
  source?: CardSource
  status?: 'pending' | 'active'
}): Promise<ReviewCard> {
  const response = await fetch(`${API_BASE}/api/cards`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { card: ReviewCard }
  return body.card
}

export async function listCards(status?: CardStatus): Promise<ReviewCard[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const response = await fetch(`${API_BASE}/api/cards${query}`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { cards: ReviewCard[] }
  return body.cards
}

export async function updateCard(
  cardId: string,
  patch: {
    front?: string
    back?: string
    status?: CardStatus
    deck_id?: string
  },
): Promise<ReviewCard> {
  const response = await fetch(`${API_BASE}/api/cards/${encodeURIComponent(cardId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { card: ReviewCard }
  return body.card
}

export async function deleteCard(cardId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/cards/${encodeURIComponent(cardId)}`, {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
}

export async function rateCard(
  cardId: string,
  rating: 1 | 2 | 3 | 4,
  durationMs?: number,
): Promise<ReviewCard> {
  const response = await fetch(
    `${API_BASE}/api/cards/${encodeURIComponent(cardId)}/review`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rating, duration_ms: durationMs }),
    },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { card: ReviewCard }
  return body.card
}

export async function undoCardRating(cardId: string): Promise<ReviewCard> {
  const response = await fetch(
    `${API_BASE}/api/cards/${encodeURIComponent(cardId)}/undo`,
    { method: 'POST' },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { card: ReviewCard }
  return body.card
}

export async function fetchReviewQueue(deckId?: string): Promise<ReviewCard[]> {
  const query = deckId ? `?deck_id=${encodeURIComponent(deckId)}` : ''
  const response = await fetch(`${API_BASE}/api/review/queue${query}`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { cards: ReviewCard[] }
  return body.cards
}

export async function fetchReviewSummary(): Promise<ReviewSummary> {
  const response = await fetch(`${API_BASE}/api/review/summary`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ReviewSummary
}

export async function fetchReviewStats(days = 30): Promise<ReviewStats> {
  const response = await fetch(
    `${API_BASE}/api/review/stats?days=${encodeURIComponent(String(days))}`,
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ReviewStats
}

export async function createDeck(name: string): Promise<Deck> {
  const response = await fetch(`${API_BASE}/api/decks`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { deck: Deck }
  return body.deck
}

export async function deleteDeck(deckId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE}/api/decks/${encodeURIComponent(deckId)}`,
    { method: 'DELETE' },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
}

export async function updateDeck(
  deckId: string,
  patch: {
    exam_date?: string | null
    clear_exam_date?: boolean
    desired_retention?: number
  },
): Promise<Deck> {
  const response = await fetch(`${API_BASE}/api/decks/${encodeURIComponent(deckId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { deck: Deck }
  return body.deck
}

export type { TocEntry }

async function extractError(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') {
      return body.detail
    }
    if (Array.isArray(body.detail)) {
      const messages = body.detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            return String(item.msg)
          }
          return null
        })
        .filter((item): item is string => Boolean(item))
      if (messages.length > 0) {
        return messages.join('；')
      }
    }
  } catch {
    // Fall through to the status-based message.
  }

  if (response.status === 401) {
    return '模型服务拒绝了请求，请检查 API Key。'
  }
  if (response.status === 404) {
    return '请求的资源不存在。'
  }
  if (response.status === 409) {
    return '资料还在解析中，请稍候。'
  }
  return `请求失败（HTTP ${response.status}）。`
}
